---
name: csharp-best-practices
description: C#, .NET, Razor, and Blazor best practices and build-time mechanical guardrails. Use when reading or editing .cs, .razor, .csproj, Directory.Build.props, Directory.Packages.props, or .NET .editorconfig files, or setting up .NET linting and architecture checks.
paths: ["**/*.cs", "**/*.razor", "**/*.csproj", "**/Directory.Build.props", "**/Directory.Packages.props"]
disable-model-invocation: true
metadata:
  opencode/autoinvoke: "false"
---

# C# best practices

Apply `principle-type-system-discipline` and `principle-boundary-discipline` first.

- Nullable reference types: Enable nullable reference types and treat nullability warnings as real defects. Do not silence warnings with `null!`, `default!`, or `#pragma warning disable`. If a verified framework contract forces suppression, limit the suppression to one line.
- Strong domain types and closed unions: Use `readonly record struct` for identifiers and validated scalars. Model finite variants with `abstract record` and `sealed record` subtypes instead of synced booleans or optional property bags. Handle variants with exhaustive `switch` expressions.
- Constructive modeling: Use `required`, `init`, or private constructors with validated factory methods (`TryParse` or `Create`). Make invalid instances impossible to construct.
- Entry-seam validation: Validate external HTTP, Razor form, JSON, queue, and configuration inputs once at the entry seam. Use the existing validation library of the repository (such as FluentValidation or DataAnnotations). Trust domain types inside internal modules.
- Project and visibility seams: Keep raw infrastructure clients, helpers, and legacy paths `internal` inside their project. Expose only the canonical `public` interface. Use `InternalsVisibleTo` only for test assemblies.
- Async, cancellation, and lifetime discipline: Flow `CancellationToken` through async seams. Do not block async calls with `.Result`, `.Wait()`, or `GetAwaiter().GetResult()`. Do not write `async void` outside framework event handlers. Do not start unawaited `Task.Run` fire-and-forget work in request paths. Inject `TimeProvider` and typed `IHttpClientFactory` clients instead of `DateTime.Now` or `new HttpClient()`.
- Razor and Blazor discipline: Keep `.razor` files focused on presentation and user interaction. Do not inject `DbContext` or raw infrastructure clients into `.razor` pages. Mark required parameters with `[Parameter, EditorRequired]`. If a `.razor` file subscribes to events or timers, implement `IDisposable` or `IAsyncDisposable`.
- Build-time mechanical guardrails first: Enforce architecture, banned APIs, and style rules in `dotnet build` and `dotnet test`. Local enforcement gives IDEs, developers, and agents immediate feedback. If MSBuild, Roslyn analyzers, `BannedSymbols.txt`, `.editorconfig`, or `dotnet test` can enforce a rule, never add a CI-only step (`azure-pipelines.yml`, `.github/workflows/*.yml`, or a CI-only script). When you configure linting, analyzers, or structural guardrails, read [`references/guardrails.md`](references/guardrails.md).
- Real tests and structured telemetry: Prefer real in-process tests (`WebApplicationFactory`, bUnit, real database containers, or local-substitutable stores) over mocks. Log with `ILogger` message templates or `[LoggerMessage]` source generators. Do not use interpolated strings in log calls or `Console.WriteLine`.

References:

- Patterns and code examples: [`references/patterns.md`](references/patterns.md)
- Build-time mechanical guardrails and linting: [`references/guardrails.md`](references/guardrails.md).
