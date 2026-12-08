# C# patterns

Code examples for the rules in [`SKILL.md`](../SKILL.md). Apply `principle-type-system-discipline` and `principle-boundary-discipline` first.

## Strong domain identifiers

Wrap primitive identifiers in `readonly record struct` types so callers cannot swap arguments. Validate once at the entry seam. Downstream modules trust the type.

```csharp
// Before: two Guid arguments compile in either order.
public Task AssignOrderAsync(Guid orderId, Guid customerId, CancellationToken cancellationToken) =>
    Task.CompletedTask;

// After: distinct value types prevent argument swaps at compile time.
public readonly record struct OrderId(Guid Value)
{
    public static bool TryParse(string? input, out OrderId result)
    {
        if (Guid.TryParse(input, out var parsed) && parsed != Guid.Empty)
        {
            result = new OrderId(parsed);
            return true;
        }

        result = default;
        return false;
    }
}

public readonly record struct CustomerId(Guid Value);

public Task AssignOrderAsync(OrderId orderId, CustomerId customerId, CancellationToken cancellationToken) =>
    Task.CompletedTask;
```

## Closed unions and exhaustive switch expressions

Model finite states as an `abstract record` with a private constructor and nested `sealed record` subtypes. The private constructor stops external modules from adding unhandled subtypes. Handle all variants in a `switch` expression.

```csharp
// Before: synced booleans and nullable fields permit contradictory states.
public sealed class LoadState
{
    public bool IsLoading { get; init; }
    public OrderSummary? Summary { get; init; }
    public string? ErrorMessage { get; init; }
}

// After: only valid states can exist.
public abstract record OrderLoadState
{
    private OrderLoadState() { }

    public sealed record Loading : OrderLoadState;
    public sealed record Ready(OrderSummary Summary) : OrderLoadState;
    public sealed record Failed(string Message) : OrderLoadState;
}

public static string FormatStatus(OrderLoadState state) => state switch
{
    OrderLoadState.Loading => "Loading",
    OrderLoadState.Ready(var summary) => $"Order {summary.Id.Value}",
    OrderLoadState.Failed(var message) => $"Error: {message}",
    _ => throw new UnreachableException($"Unhandled state: {state.GetType().Name}")
};
```

## Constructive modeling

Use `required` and `init` for immutable data shapes. When invariants constrain values, use private constructors with validated factory methods. Invalid instances cannot exist.

```csharp
// Before: a comment carries the invariant.
public sealed class BookingWindow
{
    public DateTimeOffset Start { get; set; }
    public DateTimeOffset End { get; set; } // Must satisfy End > Start.
}

// After: validated construction enforces the invariant once.
public sealed record PositiveDuration
{
    private PositiveDuration(TimeSpan value) => Value = value;

    public TimeSpan Value { get; }

    public static bool TryCreate(TimeSpan value, [NotNullWhen(true)] out PositiveDuration? duration)
    {
        if (value > TimeSpan.Zero)
        {
            duration = new PositiveDuration(value);
            return true;
        }

        duration = null;
        return false;
    }
}

public sealed record BookingWindow
{
    public required DateTimeOffset Start { get; init; }
    public required PositiveDuration Duration { get; init; }
    public DateTimeOffset End => Start + Duration.Value;
}
```

## Entry-seam validation and internal trust

Validate external requests once at the entry seam with the existing validation library of the repository. Map validated data into domain types. Internal modules trust those types and omit repeated null or format checks.

```csharp
// Entry seam: validate external payload once.
public sealed record CreateOrderRequest(string CustomerId, decimal Amount);

public sealed class CreateOrderRequestValidator : AbstractValidator<CreateOrderRequest>
{
    public CreateOrderRequestValidator()
    {
        RuleFor(x => x.CustomerId).Must(id => Guid.TryParse(id, out var g) && g != Guid.Empty);
        RuleFor(x => x.Amount).GreaterThan(0m);
    }
}

app.MapPost("/orders", async (
    CreateOrderRequest request,
    IValidator<CreateOrderRequest> validator,
    IOrderPlacer placer,
    CancellationToken cancellationToken) =>
{
    var validation = await validator.ValidateAsync(request, cancellationToken);
    if (!validation.IsValid)
    {
        return Results.ValidationProblem(validation.ToDictionary());
    }

    var command = new PlaceOrderCommand(
        new CustomerId(Guid.Parse(request.CustomerId)),
        PositiveAmount.FromValidated(request.Amount));

    var orderId = await placer.PlaceAsync(command, cancellationToken);
    return Results.Created($"/orders/{orderId.Value}", new { Id = orderId.Value });
});

// Internal module: trust domain types without repeating request validation.
public sealed class OrderPlacer(IOrderRepository repository) : IOrderPlacer
{
    public Task<OrderId> PlaceAsync(PlaceOrderCommand command, CancellationToken cancellationToken) =>
        repository.InsertAsync(command.CustomerId, command.Amount, cancellationToken);
}
```

## Project and visibility seams

Keep raw infrastructure clients, helpers, and legacy adapters `internal` inside their project. Expose only the canonical `public` interface so other projects cannot bypass the seam. Grant `InternalsVisibleTo` only to test assemblies.

```csharp
// Acme.Payments/IPaymentGateway.cs
public interface IPaymentGateway
{
    Task<PaymentReceipt> ChargeAsync(OrderId orderId, PositiveAmount amount, CancellationToken cancellationToken);
}

// Acme.Payments/Internal/RawStripeSdkAdapter.cs
internal sealed class RawStripeSdkAdapter(HttpClient httpClient) : IPaymentGateway
{
    public Task<PaymentReceipt> ChargeAsync(OrderId orderId, PositiveAmount amount, CancellationToken cancellationToken) =>
        httpClient.PostChargeAsync(orderId, amount, cancellationToken);
}
```

```xml
<!-- Acme.Payments/Acme.Payments.csproj -->
<Project Sdk="Microsoft.NET.Sdk">
  <ItemGroup>
    <InternalsVisibleTo Include="Acme.Payments.Tests" />
  </ItemGroup>
</Project>
```

## Async, cancellation, time, and HTTP lifetimes

Flow `CancellationToken` through async seams. Inject `TimeProvider` and typed `IHttpClientFactory` clients instead of calling `DateTime.Now` or `new HttpClient()`. Do not block async calls or start unawaited `Task.Run` work in request paths.

```csharp
// Before: blocking wait, ambient clock, socket exhaustion, and fire-and-forget work.
public sealed class LegacyBillingAdapter
{
    public Invoice FetchInvoice(OrderId orderId)
    {
        using var client = new HttpClient();
        var issuedAt = DateTime.Now;
        var invoice = client.GetFromJsonAsync<Invoice>($"https://billing.internal/orders/{orderId.Value}").Result!;
        _ = Task.Run(() => NotifyAudit(orderId, issuedAt));
        return invoice;
    }
}

// After: async all the way, cancellation-aware, deterministic time, and pooled HTTP sockets.
public sealed class BillingAdapter(HttpClient httpClient, TimeProvider timeProvider, IAuditWriter auditWriter)
{
    public async Task<Invoice> FetchInvoiceAsync(OrderId orderId, CancellationToken cancellationToken)
    {
        var checkedAt = timeProvider.GetUtcNow();
        var invoice = await httpClient.GetFromJsonAsync<Invoice>(
            $"orders/{orderId.Value}",
            cancellationToken);

        if (invoice is null)
        {
            throw new InvalidOperationException($"Billing returned an empty payload for {orderId.Value}.");
        }

        await auditWriter.RecordAsync(orderId, checkedAt, cancellationToken);
        return invoice;
    }
}

// Registration in Program.cs:
builder.Services.AddSingleton(TimeProvider.System);
builder.Services.AddHttpClient<BillingAdapter>(client =>
{
    client.BaseAddress = new Uri("https://billing.internal/");
});
```

## Razor and Blazor presentation seams

Keep `.razor` files focused on presentation and user interaction. Inject narrow application interfaces instead of `DbContext` or raw infrastructure clients. Mark required parameters with `[Parameter, EditorRequired]`, and dispose event or timer subscriptions.

```razor
@* Before: direct DbContext access, optional parameter, and leaked subscription. *@
@inject AppDbContext Db
@inject OrderStatusFeed Feed

<h3>Order @OrderId</h3>

@code {
    [Parameter]
    public Guid OrderId { get; set; }

    protected override void OnInitialized()
    {
        Feed.StatusChanged += HandleStatusChanged;
    }

    private void HandleStatusChanged() => InvokeAsync(StateHasChanged);
}
```

```razor
@* After: narrow query interface, required parameter, and deterministic disposal. *@
@implements IDisposable
@inject IOrderSummaryQueries Queries
@inject OrderStatusFeed Feed

<h3>Order @OrderId.Value</h3>

@code {
    private readonly CancellationTokenSource _disposeCts = new();
    private OrderSummary? _summary;

    [Parameter, EditorRequired]
    public OrderId OrderId { get; set; }

    protected override void OnInitialized()
    {
        Feed.StatusChanged += HandleStatusChanged;
    }

    protected override async Task OnParametersSetAsync()
    {
        _summary = await Queries.GetSummaryAsync(OrderId, _disposeCts.Token);
    }

    private void HandleStatusChanged() => _ = InvokeAsync(StateHasChanged);

    public void Dispose()
    {
        Feed.StatusChanged -= HandleStatusChanged;
        _disposeCts.Cancel();
        _disposeCts.Dispose();
    }
}
```

## Structured telemetry

Use `[LoggerMessage]` source generators or `ILogger` message templates with named placeholders. Do not pass interpolated strings to `ILogger`, and do not write to `Console.WriteLine` in shipped modules.

```csharp
// Before: allocates formatted strings and loses structured fields.
Console.WriteLine($"Order {orderId.Value} failed for customer {customerId.Value}");
logger.LogError($"Order {orderId.Value} failed for customer {customerId.Value}");

// After: zero-allocation source-generated structured logging.
internal static partial class OrderLog
{
    [LoggerMessage(
        EventId = 1001,
        Level = LogLevel.Error,
        Message = "Order {OrderId} failed for customer {CustomerId}.")]
    public static partial void OrderFailed(
        ILogger logger,
        Guid orderId,
        Guid customerId,
        Exception exception);
}
```
