# C# mechanical guardrails

Enforce architecture rules, banned APIs, and code style directly in `dotnet build` and `dotnet test`. If MSBuild, Roslyn analyzers, or `dotnet test` can enforce a rule, do not add a CI-only step (`azure-pipelines.yml`, `.github/workflows/*.yml`, or CI grep scripts).

## Core rule: local build and test first

CI-only pipeline checks fail too late. IDEs (Visual Studio, Rider, and VS Code) do not run pipeline YAML files. Coding agents and developers who run `dotnet build` and `dotnet test` locally miss CI-only rules until after a push.

A rule wired into MSBuild, `.editorconfig`, Roslyn analyzers, or `dotnet test` runs everywhere with one configuration. The IDE flags violations during edits. Local `dotnet build` and `dotnet test` catch violations before a commit. CI runs the same commands and enforces the same rule automatically.

## Escalation ladder

Pick the first mechanism in this ladder that enforces the rule. If a cheaper level blocks the violation, do not write a custom Roslyn analyzer.

### 1. Visibility and `.csproj` seams

Make raw infrastructure clients, low-level helpers, and legacy implementations `internal` inside their project. Expose only the canonical `public` interface across project references. Grant `InternalsVisibleTo` only to test assemblies.

The C# compiler blocks external bypasses with zero extra packages or runtime cost.

### 2. MSBuild and `.editorconfig` compiler baseline

Configure repository-wide compiler defaults in `Directory.Build.props` at the solution root.

```xml
<Project>
  <PropertyGroup>
    <Nullable>enable</Nullable>
    <AnalysisLevel>latest-recommended</AnalysisLevel>
    <EnforceCodeStyleInBuild>true</EnforceCodeStyleInBuild>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
  </PropertyGroup>
</Project>
```

If a legacy repository cannot enable `<TreatWarningsAsErrors>true</TreatWarningsAsErrors>` immediately, promote specific diagnostics with `<WarningsAsErrors>$(WarningsAsErrors);RS0030;CA2016;IDE0005</WarningsAsErrors>`.

CAUTION: Do not omit `<EnforceCodeStyleInBuild>true</EnforceCodeStyleInBuild>`. Without that property, `IDE*` rules configured in `.editorconfig` stay silent during `dotnet build` and only appear inside an IDE.

### 3. Roslyn `BannedApiAnalyzers` (`BannedSymbols.txt`)

Use `Microsoft.CodeAnalysis.BannedApiAnalyzers` to ban raw framework APIs, unsafe constructors, or legacy adapters across every project. Razor compiles `.razor` files into C# before Roslyn runs. As a result, `BannedSymbols.txt` catches banned symbols inside `.razor` files automatically during `dotnet build`.

Add the analyzer and `BannedSymbols.txt` once in `Directory.Build.props`:

```xml
<Project>
  <ItemGroup>
    <PackageReference Include="Microsoft.CodeAnalysis.BannedApiAnalyzers" Version="3.3.4" PrivateAssets="all" />
    <AdditionalFiles Include="$(MSBuildThisFileDirectory)BannedSymbols.txt" />
  </ItemGroup>
</Project>
```

Promote diagnostic `RS0030` to `error` in `.editorconfig`:

```ini
[*.{cs,razor}]
dotnet_diagnostic.RS0030.severity = error
```

List banned types (`T:`), methods (`M:`), and properties (`P:`) in `BannedSymbols.txt` with an actionable redirect message after the semicolon. Note that `M:` entries match exact `DocumentationCommentId` parameter signatures, so ban constructors or whole types when you want to cover every overload:

```text
M:System.Net.Http.HttpClient.#ctor;Use a typed IHttpClientFactory client instead of new HttpClient().
M:System.Net.Http.HttpClient.#ctor(System.Net.Http.HttpMessageHandler);Use a typed IHttpClientFactory client instead of new HttpClient().
M:System.Net.Http.HttpClient.#ctor(System.Net.Http.HttpMessageHandler,System.Boolean);Use a typed IHttpClientFactory client instead of new HttpClient().
T:System.Console;Use ILogger or [LoggerMessage] instead of System.Console.
P:System.DateTime.Now;Inject TimeProvider instead of DateTime.Now.
P:System.Threading.Tasks.Task`1.Result;Await the task instead of blocking with Task<T>.Result.
```

Use `T:System.Net.Http.HttpClient` only when all callers outside one adapter project must use an application interface instead of `HttpClient`. To catch every blocking wait overload (`Task.Wait`, `WaitAll`, `GetResult`), enable analyzer rules such as `MA0045` or `VSTHRD002`.

### 4. Existing analyzer packs promoted to `error`

Before you write custom checks, inspect installed analyzer packs and built-in .NET SDK `CA*` and `IDE*` rules. Common packs include `Meziantou.Analyzer`, `Roslynator`, and `StyleCop.Analyzers`.

Promote each rule that enforces a real defect to `error` in `.editorconfig`:

```ini
[*.{cs,razor}]
dotnet_diagnostic.CA2016.severity = error
dotnet_diagnostic.CA2254.severity = error
dotnet_diagnostic.MA0040.severity = error
dotnet_diagnostic.MA0045.severity = error
```

### 5. Architecture tests in `dotnet test`

Use `NetArchTest.Rules` or `ArchUnitNET` in the existing test suite. Enforce namespace seams, layer dependencies, `sealed` modifiers, and attribute contracts. Architecture tests run on every local `dotnet test` invocation.

```csharp
using NetArchTest.Rules;
using Xunit;

public sealed class ArchitectureGuardrailTests
{
    [Fact]
    public void Blazor_pages_must_not_depend_on_DbContext_or_Infrastructure()
    {
        var result = Types.InAssembly(typeof(App).Assembly)
            .That()
            .ResideInNamespace("Acme.Web.Pages")
            .ShouldNot()
            .HaveDependencyOnAny("Microsoft.EntityFrameworkCore", "Acme.Infrastructure")
            .GetResult();

        Assert.True(
            result.IsSuccessful,
            $"Blazor pages bypassed application interfaces: {string.Join(", ", result.FailingTypeNames ?? [])}");
    }

    [Fact]
    public void Command_handlers_must_be_sealed()
    {
        var result = Types.InAssembly(typeof(PlaceOrderHandler).Assembly)
            .That()
            .HaveNameEndingWith("Handler")
            .And()
            .AreClasses()
            .Should()
            .BeSealed()
            .GetResult();

        Assert.True(
            result.IsSuccessful,
            $"Handlers must be sealed: {string.Join(", ", result.FailingTypeNames ?? [])}");
    }
}
```

### 6. Razor markup and static-file checks inside `dotnet test`

Roslyn analyzes the C# generated from `.razor` files, not raw HTML tags, CSS classes, or static markup attributes. When a rule checks raw `.razor` markup or static files (such as banned HTML tags or legacy CSS classes), write a fast test inside the existing test project.

```csharp
using Xunit;

public sealed class RazorMarkupGuardrailTests
{
    private static readonly HashSet<string> LegacyAllowlist = new(StringComparer.OrdinalIgnoreCase)
    {
        "Pages/LegacyCheckout.razor"
    };

    [Fact]
    public void Razor_files_must_not_use_inline_style_attributes()
    {
        var webRoot = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "../../../../src/Acme.Web"));
        var violations = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        foreach (var file in Directory.EnumerateFiles(webRoot, "*.razor", SearchOption.AllDirectories))
        {
            var relativePath = Path.GetRelativePath(webRoot, file).Replace('\\', '/');
            var content = File.ReadAllText(file);
            if (content.Contains("style=\"", StringComparison.OrdinalIgnoreCase))
            {
                violations.Add(relativePath);
            }
        }

        var unexpected = violations.Except(LegacyAllowlist, StringComparer.OrdinalIgnoreCase).Order().ToArray();
        Assert.Empty(unexpected);

        var cleanedAllowlistEntries = LegacyAllowlist.Except(violations, StringComparer.OrdinalIgnoreCase).Order().ToArray();
        Assert.Empty(cleanedAllowlistEntries);
    }
}
```

This test runs inside `dotnet test` in milliseconds and enforces the same rule locally and in CI.

### 7. Custom Roslyn `DiagnosticAnalyzer`

If semantic or data-flow checks exceed levels 1 through 6, write a custom Roslyn `DiagnosticAnalyzer`. Examples include banning specific argument combinations or requiring disposal of custom subscriptions.

Target `netstandard2.0` in the analyzer project and reference it from `Directory.Build.props`:

```xml
<Project>
  <ItemGroup Condition="'$(MSBuildProjectName)' != 'Acme.Analyzers'">
    <ProjectReference Include="$(MSBuildThisFileDirectory)tools/Acme.Analyzers/Acme.Analyzers.csproj"
                      OutputItemType="Analyzer"
                      ReferenceOutputAssembly="false" />
  </ItemGroup>
</Project>
```

## Legacy quarantine without weakening new code

Do not delay a guardrail until every legacy caller migrates. Enforce `error` for all new code immediately and isolate legacy exceptions in one explicit quarantine:

1. For architecture or markup tests, list existing legacy files in one allowlist array inside the test.
2. Fail the test on any violation outside the allowlist.
3. When an allowlisted file becomes clean, fail the test so the allowlist shrinks over time.
4. For `.editorconfig` analyzer rules, apply scoped `suggestion` overrides only to the exact legacy directory so `<TreatWarningsAsErrors>true</TreatWarningsAsErrors>` stays active elsewhere:

```ini
[*.{cs,razor}]
dotnet_diagnostic.RS0030.severity = error

[src/Acme.Legacy/**.{cs,razor}]
dotnet_diagnostic.RS0030.severity = suggestion
```

Remove each override as soon as the legacy module migration finishes.

## Negative verification

Always test that a new guardrail fails before you finish:

1. Introduce one deliberate violation in a real `.cs` or `.razor` file.
2. Run `dotnet build` or `dotnet test`.
3. Make sure that the command fails with the exact diagnostic ID and redirect message.
4. Remove the temporary probe. Run `dotnet build` and `dotnet test` again to make sure that both pass.

## Disallowed shortcuts

Reject any guardrail change that uses one of these shortcuts:

- Adding a CI-only pipeline step (`azure-pipelines.yml`, `.github/workflows/*.yml`, or a standalone CI script) for a rule that MSBuild, Roslyn analyzers, or `dotnet test` can enforce locally
- Adding `IDE*` rules to `.editorconfig` without enabling `<EnforceCodeStyleInBuild>true</EnforceCodeStyleInBuild>` in `Directory.Build.props`
- Leaving a new guardrail at `warning` severity without `<TreatWarningsAsErrors>true</TreatWarningsAsErrors>` or targeted `<WarningsAsErrors>`
- Adding global `<NoWarn>` entries or `#pragma warning disable` blocks that silence real defects.
