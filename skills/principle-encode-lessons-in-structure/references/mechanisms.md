# Enforcement mechanisms

Choose the cheapest structural check that enforces the rule in the target repository's existing toolchain. Do not write a custom compiler plugin or custom lint rule when visibility, a banned-symbol list, or an architecture test already enforces the constraint.

## Selection rules

1. Inspect the repository's existing build, compiler, linter, and CI setup before you choose a mechanism.
2. Prefer compile-time or static checks that run in normal local builds and CI without extra setup.
3. If the compiler, analyzer, linter, or local tests can enforce a rule, never add a CI-only check (`azure-pipelines.yml`, `.github/workflows/*.yml`, or CI-only scripts). Enforce rules in local build or test commands so IDEs, developers, and agents catch violations early.
4. Write an actionable diagnostic message that names the canonical module or abstraction the caller must use instead.
5. Run a negative verification check before you finish. Introduce one deliberate violation, make sure that the build or test fails with the expected diagnostic, and remove the probe.

## C#, .NET, and Blazor

Pick the first mechanism in this list that fits the constraint. Read [the C# guardrails guide](../../csharp-best-practices/references/guardrails.md) for full configuration snippets.

1. **Visibility and `.csproj` seams.** Make raw helpers or low-level clients `internal` inside their owning project and expose only the canonical interface as `public`. The compiler blocks external bypasses with zero extra tooling.
2. **`BannedApiAnalyzers` with `BannedSymbols.txt`.** Use this to ban raw APIs, legacy constructors, or direct framework calls across C# and Blazor `.razor` files. Reference `Microsoft.CodeAnalysis.BannedApiAnalyzers` in `Directory.Build.props`, include `BannedSymbols.txt` as an `<AdditionalFiles>` item, and set `dotnet_diagnostic.RS0030.severity = error` in `.editorconfig`. Put the redirect message after the semicolon:

```text
T:System.Net.Http.HttpClient;Use IAcmeApiClient instead of raw HttpClient.
P:System.DateTime.Now;Inject TimeProvider instead.
```

3. **Architecture tests (`NetArchTest.Rules` or `ArchUnitNET`).** Use this in the existing xUnit or NUnit test suite to enforce namespace, layer, inheritance, visibility, or attribute rules (for example, blocking Blazor pages from referencing `AppDbContext` or requiring handlers to be `sealed`). Keep legacy exceptions in one explicit, shrinking allowlist so all new violations fail `dotnet test`.
4. **`.editorconfig` severities and analyzer packs.** Set `<EnforceCodeStyleInBuild>true</EnforceCodeStyleInBuild>` in `Directory.Build.props` so `IDE*` rules run during `dotnet build`. Promote SDK `CA*` and `IDE*` rules or analyzer pack rules (`Meziantou.Analyzer`, `Roslynator`, `StyleCop.Analyzers`) to `error` in `.editorconfig`.
5. **Razor markup tests in `dotnet test`.** When a rule inspects raw `.razor` markup that Roslyn skips, add a `dotnet test` check with a shrinking allowlist. Do not put raw `.razor` markup checks in CI-only scripts.
6. **Custom Roslyn `DiagnosticAnalyzer`.** Use this only when semantic or data-flow rules cannot be expressed with visibility, `BannedSymbols.txt`, or architecture tests (for example, banning specific argument combinations or enforcing disposal on event subscriptions). Place it in a `netstandard2.0` analyzer project referenced from `Directory.Build.props` with `OutputItemType="Analyzer"` and `ReferenceOutputAssembly="false"`.

## TypeScript and JavaScript

Pick the first mechanism in this list that fits the constraint.

1. **Types and module exports.** Use discriminated unions, branded types, and `package.json` `exports` maps so invalid states or deep internal imports fail type-checking or resolution.
2. **ESLint or Biome built-in rules.** Use ESLint `no-restricted-imports`, `no-restricted-syntax`, or Biome lint rules to ban raw helpers or legacy paths. Include a custom message pointing callers to the canonical module.
3. **Graph and dead-code analyzers.** Use `dependency-cruiser`, `eslint-plugin-boundaries`, or `knip` when already installed to ban cross-module seam violations, circular dependencies, or unused exports.
4. **Custom lint rule.** Write a custom ESLint plugin rule only when AST syntax checks go beyond `no-restricted-syntax`.

## Python, Go, and Rust

Apply the same escalation order in other languages:

- **Python.** Use `ruff` rules (`TID251` banned-api with custom messages, `TID252` relative import bans), `mypy` or `pyright` strictness, and `import-linter` for module contracts.
- **Go.** Use compiler-enforced `internal/` packages first, then `golangci-lint` (`forbidigo` for banned calls with redirect messages, `depguard` for import bans).
- **Rust.** Use `pub(crate)` visibility and newtype wrappers first, then `clippy.toml` `disallowed-methods` and `disallowed-types` with `#[deny(...)]`.

## Cross-language pattern checks

When one structural rule spans multiple languages (such as C# and TypeScript), run `ast-grep` (`sgconfig.yml`) or Semgrep if installed. Otherwise, add a fast repository test that checks forbidden patterns outside a frozen allowlist. Wire the check into local builds or tests so CI runs the same command.

## Legacy quarantine pattern

Do not delay a guardrail until every legacy caller migrates. Turn the rule on as a hard error for all new code immediately:

1. Record existing legacy call sites in one explicit allowlist (a scoped `BannedSymbols.txt` override, an architecture-test allowlist array, an ESLint `overrides` list, or a dedicated legacy directory).
2. Fail local builds or tests and CI on any violation outside the allowlist.
3. Fail or warn when an allowlisted entry becomes clean so the list only shrinks over time.
