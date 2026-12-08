import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ATLAS_SCRIPT = REPO / "skills/improve-codebase-architecture/scripts/build-atlas.py"


def git(cwd: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True)


class BuildAtlasTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "app"
        self.cache_root = Path(self.temp.name) / "xdg-cache"
        self.root.mkdir()
        self.seed_fixture_repo()

    def write(self, rel: str, content: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def seed_fixture_repo(self) -> None:
        self.write(".editorconfig", "root = true\n")
        self.write("BannedSymbols.txt", "M:System.DateTime.get_Now;Use TimeProvider\n")
        self.write("sgconfig.yml", "ruleDirs:\n  - rules\n")
        self.write(
            "Directory.Build.props",
            """<Project>
  <PropertyGroup>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Microsoft.CodeAnalysis.BannedApiAnalyzers" Version="3.3.4" />
    <PackageReference Include="StyleCop.Analyzers" Version="1.2.0" />
    <PackageReference Include="NetArchTest.Rules" Version="1.3.2" />
  </ItemGroup>
</Project>
""",
        )

        self.write(
            "src/Core/Core.csproj",
            """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><RootNamespace>Acme.Core</RootNamespace></PropertyGroup>
</Project>
""",
        )
        self.write(
            "src/Web/Web.csproj",
            """<Project Sdk="Microsoft.NET.Sdk.Web">
  <ItemGroup>
    <ProjectReference Include="..\\Core\\Core.csproj" />
  </ItemGroup>
</Project>
""",
        )
        self.write(
            "src/Core/Billing/InvoiceEngine.cs",
            """using Acme.Core.Orders;
namespace Acme.Core.Billing;

public class InvoiceEngine
{
    // HACK: workaround for stale tax state
    #pragma warning disable CS8602
    public InvoiceEngine(A a, B b, C c, D d, E e, F f) {}
    public void Run(bool dryRun, bool skipTax, bool isLegacy) { var x = default!; }
}
""",
        )
        self.write(
            "src/Core/Orders/OrderProcessor.cs",
            """using Acme.Core.Billing;
namespace Acme.Core.Orders;

public class OrderProcessor {}
""",
        )
        self.write("src/Core/Billing/InvoiceEngine.g.cs", "using Acme.Core.Orders;\n// HACK\n")
        self.write("src/Core/obj/Debug/Auto.cs", "// HACK\n")
        self.write("src/Web/wwwroot/lib/bootstrap/bootstrap.js", "// HACK\n")

        self.write(
            "src/Web/Pages/Dashboard.razor",
            """@using Acme.Core.Billing
@using Acme.Core.Orders
@inject InvoiceEngine Invoices
@inject OrderProcessor Orders
@inject ILogger Log
@inject IAuth Auth
@inject IClock Clock
<h1>Dashboard</h1>
""",
        )

        self.write(
            "agent/tsconfig.json",
            """{
  // JSONC comment should parse cleanly
  "compilerOptions": {
    "baseUrl": ".",
    "paths": {
      "@/*": ["src/*"],
    },
  },
}
""",
        )
        self.write("agent/eslint.config.mjs", "export default [];\n")
        self.write(
            "agent/src/planner/plan.ts",
            """import { runTool } from '@/runner/exec';
export interface PlanOpts {
  dryRun?: boolean;
  skipAuth?: boolean;
  forceRetry?: boolean;
  legacyMode?: boolean;
}
export function plan(): any {
  // FIXME: temporary escape
  return runTool() as any;
}
""",
        )
        self.write(
            "agent/src/runner/exec.ts",
            """import { plan } from '@/planner/plan';
export function runTool() {
  return plan;
}
""",
        )

        git(self.root, "init")
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "chore: initial fixture")

        for idx in range(2):
            self.write(
                "src/Core/Billing/InvoiceEngine.cs",
                (self.root / "src/Core/Billing/InvoiceEngine.cs").read_text() + f"\n// patch {idx}\n",
            )
            self.write(
                "src/Core/Orders/OrderProcessor.cs",
                (self.root / "src/Core/Orders/OrderProcessor.cs").read_text() + f"\n// patch {idx}\n",
            )
            git(self.root, "add", ".")
            git(self.root, "commit", "-m", f"fix: billing order sync bug {idx}")

    def run_atlas(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "XDG_CACHE_HOME": str(self.cache_root)}
        return subprocess.run(
            [sys.executable, str(ATLAS_SCRIPT), str(self.root), *args],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )

    def test_json_atlas_extracts_csharp_blazor_ts_git_and_guardrails(self):
        before_files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if ".git" not in p.parts)
        proc = self.run_atlas("--format", "json")
        atlas = json.loads(proc.stdout)

        after_files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if ".git" not in p.parts)
        self.assertEqual(before_files, after_files)

        self.assertEqual(atlas["totals"]["files"], 6)
        self.assertEqual(atlas["totals"]["languages"]["csharp"], 2)
        self.assertEqual(atlas["totals"]["languages"]["blazor"], 1)
        self.assertEqual(atlas["totals"]["languages"]["typescript"], 2)
        self.assertEqual(atlas["totals"]["languages"]["javascript"], 1)
        self.assertFalse(
            any(item["module"].startswith("Web/wwwroot") for item in atlas["smell_density"])
        )

        proj_map = {p["name"]: p["references"] for p in atlas["dotnet_projects"]}
        self.assertEqual(proj_map["Web"], ["Core"])
        self.assertEqual(proj_map["Core"], [])

        self.assertIn(["Core/Billing", "Core/Orders"], atlas["module_cycles"])
        self.assertIn(["agent/src/planner/plan.ts", "agent/src/runner/exec.ts"], atlas["file_cycles"])

        high_di = {item["file"]: item["injected_count"] for item in atlas["high_di_files"]}
        self.assertEqual(high_di["src/Core/Billing/InvoiceEngine.cs"], 6)
        self.assertEqual(high_di["src/Web/Pages/Dashboard.razor"], 5)

        flag_bloat = {item["file"]: item["bool_flag_count"] for item in atlas["flag_bloat_files"]}
        self.assertEqual(flag_bloat["src/Core/Billing/InvoiceEngine.cs"], 3)
        self.assertEqual(flag_bloat["agent/src/planner/plan.ts"], 4)

        self.assertTrue(atlas["git"]["available"])
        hotfix_files = {item["file"]: item["fix_commits"] for item in atlas["git"]["hotfix_files"]}
        self.assertEqual(hotfix_files["src/Core/Billing/InvoiceEngine.cs"], 2)
        cochange = {(item["module_a"], item["module_b"]): item["commits"] for item in atlas["git"]["cochange_modules"]}
        self.assertEqual(cochange[("Core/Billing", "Core/Orders")], 3)

        gt = atlas["guardrail_toolchain"]
        self.assertIn("Microsoft.CodeAnalysis.BannedApiAnalyzers", gt["dotnet_analyzers"])
        self.assertIn("StyleCop.Analyzers", gt["dotnet_analyzers"])
        self.assertIn("NetArchTest.Rules", gt["dotnet_analyzers"])
        self.assertIn("Directory.Build.props", gt["dotnet_treat_warnings_as_errors"])
        cfg_paths = {c["path"] for c in gt["configs"]}
        self.assertIn("BannedSymbols.txt", cfg_paths)
        self.assertIn("sgconfig.yml", cfg_paths)
        self.assertIn("agent/eslint.config.mjs", cfg_paths)

    def test_markdown_and_user_local_cache_never_write_into_repo(self):
        first = self.run_atlas("--cache")
        self.assertIn("# Structural Atlas:", first.stdout)
        self.assertIn("## .NET Project Reference Graph", first.stdout)
        self.assertIn("Core/Billing -> Core/Orders", first.stdout)

        cached_files = list((self.cache_root / "improve-codebase-architecture").glob("atlas-*.md"))
        self.assertEqual(len(cached_files), 1)
        self.assertFalse((self.root / ".cache").exists())

        second = self.run_atlas("--cache")
        self.assertEqual(first.stdout, second.stdout)

    def test_scope_restricts_analysis(self):
        proc = self.run_atlas("--scope", "agent", "--format", "json")
        atlas = json.loads(proc.stdout)
        self.assertEqual(atlas["scope"], "agent")
        self.assertNotIn("csharp", atlas["totals"]["languages"])
        self.assertNotIn("blazor", atlas["totals"]["languages"])
        self.assertEqual(atlas["totals"]["languages"]["typescript"], 2)


if __name__ == "__main__":
    unittest.main()
