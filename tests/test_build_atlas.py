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


class TopologyAndHotspotsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "platform"
        self.cache_root = Path(self.temp.name) / "xdg-cache"
        self.root.mkdir()
        self.seed_rich_repo()

    def write(self, rel: str, content: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def seed_rich_repo(self) -> None:
        self.write(
            "Directory.Packages.props",
            """<Project>
  <ItemGroup>
    <PackageVersion Include="Microsoft.EntityFrameworkCore.SqlServer" Version="8.0.0" />
    <PackageVersion Include="FluentValidation.AspNetCore" Version="11.3.0" />
    <PackageVersion Include="Polly.Core" Version="8.2.0" />
    <PackageVersion Include="StackExchange.Redis" Version="2.7.0" />
  </ItemGroup>
</Project>
""",
        )
        self.write(
            "src/Billing/Billing.csproj",
            """<Project Sdk="Microsoft.NET.Sdk.Web">
  <ItemGroup>
    <PackageReference Include="Dapper" />
  </ItemGroup>
</Project>
""",
        )
        self.write(
            "src/Billing/Api/InvoicesController.cs",
            """namespace Acme.Billing.Api;

[ApiController]
public class InvoicesController : ControllerBase
{
    private readonly HttpClient _http;
    private readonly object _gate = new();

    public async Task CreateInvoiceAsync()
    {
        if (!User.IsInRole("Admin")) return;
        await using var tx = await _db.Database.BeginTransactionAsync();
        await _db.SaveChangesAsync();
        await tx.CommitAsync();
        await _http.PostAsJsonAsync("https://hooks.slack.com/webhook", new { ok = true });
        await _mailer.SendEmailAsync("ops@example.com");
        _memoryCache.Remove("invoices");
        lock (_gate) { }
    }
}
""",
        )
        self.write(
            "src/Billing/Workers/RetryWorker.cs",
            """namespace Acme.Billing.Workers;

public class RetryWorker : BackgroundService
{
    public void Kick()
    {
        _ = Task.Run(() => DoWork());
        _ = Task.Delay(500);
        _ = Task.Delay(1000);
    }
}
""",
        )
        self.write(
            "src/Billing/Events/OrderCreatedConsumer.cs",
            """namespace Acme.Billing.Events;

public class OrderCreatedConsumer : IConsumer<OrderCreated>
{
    public void Handle() {}
}
""",
        )
        self.write(
            "src/Billing/Pages/Invoices.razor",
            """@page "/invoices"
@* @page "/commented" *@
<h1>Invoices</h1>
""",
        )
        self.write(
            "src/Billing/Comments/CommentOnlyNoise.cs",
            """namespace Acme.Billing.Comments;

// SaveChanges and fetch(
/*
 * BeginTransaction();
 * await _http.PostAsJsonAsync("https://example.com");
 * Task.Run(() => {});
 * [ApiController]
 * User.IsInRole("Admin")
 * Cache.Remove("k");
 * lock (_sync) {}
 */
public class CommentOnlyNoise
{
    public int Value => 42;
}
""",
        )

        self.write(
            "web/package.json",
            """{
  "name": "@acme/web",
  "dependencies": {
    "prisma": "^5.0.0",
    "zod": "^3.23.0",
    "ioredis": "^5.4.0"
  }
}
""",
        )
        self.write(
            "web/node_modules/ignored-pkg/package.json",
            """{
  "name": "ignored-pkg",
  "dependencies": {
    "bullmq": "^5.0.0",
    "hangfire": "^1.0.0"
  }
}
""",
        )
        self.write(
            "web/app/api/orders/route.ts",
            """export async function POST(req: Request) {
  requireAuth(req);
  await prisma.$transaction(async (tx) => {
    await tx.order.create({ data: {} });
  });
  await fetch("https://api.stripe.com/v1/charges");
  queryClient.invalidateQueries(["orders"]);
  setTimeout(() => console.log("retry"), 1000);
  return new Response("ok");
}
""",
        )
        self.write(
            "web/app/orders/page.tsx",
            """export default function OrdersPage() {
  // prisma.order.create( and fetch(
  return null;
}
""",
        )
        self.write(
            "web/src/workers/queue.ts",
            """const worker = new Worker("jobs", async () => {});
bus.subscribe("orders.created", () => {});
export { worker };
""",
        )

        self.write(
            "services/pyapi/pyproject.toml",
            """[project]
name = "pyapi"
dependencies = [
    "sqlalchemy>=2.0",
    "pydantic[email]~=2.7",
    "tenacity>=8.2",
]
""",
        )
        self.write(
            "services/pyapi/views.py",
            """# INSERT INTO orders and webhook and time.sleep(1) and @shared_task
@router.post("/sync")
def sync():
    return {"ok": True}
""",
        )
        self.write(
            "services/pyapi/tasks.py",
            """@shared_task
def sync_task():
    asyncio.create_task(run())
    time.sleep(2)
""",
        )

        self.write(
            "services/goapi/go.mod",
            """module example.com/goapi

go 1.22

require (
\tgorm.io/gorm v1.25.7
\tgithub.com/redis/go-redis/v9 v9.5.1 // indirect
)
""",
        )
        self.write(
            "services/goapi/main.go",
            """package main

func main() {
    http.HandleFunc("/health", func() {})
    go func() {}()
}
""",
        )

        self.write(
            "services/rsapi/Cargo.toml",
            """[package]
name = "rsapi"
version = "0.1.0"

[dependencies]
sqlx = "0.7"
""",
        )
        self.write(
            "services/rsapi/src/lib.rs",
            """pub fn routes() {
    app.route("/items", get(list));
}
""",
        )
        self.write("docs/empty-scope/notes.ts", "export const ok = true;\n")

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

    def test_topology_infrastructure_entry_points_and_hotspots_json(self):
        before_files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        proc = self.run_atlas("--format", "json")
        atlas = json.loads(proc.stdout)
        after_files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertEqual(before_files, after_files)

        infra = atlas["infrastructure"]
        self.assertEqual(infra["manifests_scanned"], 6)
        caps = infra["capabilities"]
        self.assertIn("Microsoft.EntityFrameworkCore.SqlServer", caps["persistence_orm"])
        self.assertIn("Dapper", caps["persistence_orm"])
        self.assertIn("prisma", caps["persistence_orm"])
        self.assertIn("sqlalchemy", caps["persistence_orm"])
        self.assertIn("gorm.io/gorm", caps["persistence_orm"])
        self.assertIn("sqlx", caps["persistence_orm"])
        self.assertIn("FluentValidation.AspNetCore", caps["validation"])
        self.assertIn("zod", caps["validation"])
        self.assertIn("pydantic", caps["validation"])
        self.assertIn("Polly.Core", caps["resilience"])
        self.assertIn("tenacity", caps["resilience"])
        self.assertIn("StackExchange.Redis", caps["caching"])
        self.assertIn("ioredis", caps["caching"])
        self.assertIn("github.com/redis/go-redis/v9", caps["caching"])
        self.assertEqual(caps["messaging_or_events"], [])
        self.assertEqual(caps["background_jobs_or_workflows"], [])
        self.assertEqual(
            infra["absent_capabilities"],
            ["messaging_or_events", "background_jobs_or_workflows"],
        )

        ep = atlas["entry_points"]
        self.assertEqual(ep["counts"]["http_api"], 5)
        self.assertEqual(ep["counts"]["background_worker"], 3)
        self.assertEqual(ep["counts"]["ui_page"], 2)
        self.assertEqual(ep["counts"]["message_consumer"], 2)
        self.assertEqual(ep["total"], 12)
        self.assertTrue(any(m["module"] == "Billing/Api" for m in ep["top_modules"]))

        mh = atlas["mechanism_hotspots"]
        dw_by_file = {item["file"]: item for item in mh["dual_write_files"]}
        self.assertIn("src/Billing/Api/InvoicesController.cs", dw_by_file)
        self.assertIn("SaveChanges", dw_by_file["src/Billing/Api/InvoicesController.cs"]["persistence_signals"])
        self.assertIn("BeginTransaction", dw_by_file["src/Billing/Api/InvoicesController.cs"]["persistence_signals"])
        self.assertIn("HttpClient", dw_by_file["src/Billing/Api/InvoicesController.cs"]["external_io_signals"])
        self.assertIn("PostAsJsonAsync", dw_by_file["src/Billing/Api/InvoicesController.cs"]["external_io_signals"])
        self.assertIn("SendEmail", dw_by_file["src/Billing/Api/InvoicesController.cs"]["external_io_signals"])
        self.assertIn("webhook", dw_by_file["src/Billing/Api/InvoicesController.cs"]["external_io_signals"])
        self.assertIn("Slack", dw_by_file["src/Billing/Api/InvoicesController.cs"]["external_io_signals"])

        self.assertIn("web/app/api/orders/route.ts", dw_by_file)
        self.assertIn("$transaction", dw_by_file["web/app/api/orders/route.ts"]["persistence_signals"])
        self.assertIn(".create(", dw_by_file["web/app/api/orders/route.ts"]["persistence_signals"])
        self.assertIn("fetch(", dw_by_file["web/app/api/orders/route.ts"]["external_io_signals"])
        self.assertIn("Stripe", dw_by_file["web/app/api/orders/route.ts"]["external_io_signals"])

        self.assertNotIn("src/Billing/Comments/CommentOnlyNoise.cs", dw_by_file)
        self.assertNotIn("web/app/orders/page.tsx", dw_by_file)
        self.assertNotIn("services/pyapi/views.py", dw_by_file)

        ff_list = mh["fire_and_forget_files"]
        self.assertEqual(ff_list[0]["file"], "src/Billing/Workers/RetryWorker.cs")
        self.assertEqual(ff_list[0]["count"], 3)
        self.assertEqual(ff_list[0]["signals"], ["Task.Delay(", "Task.Run("])
        ff_by_file = {item["file"]: item for item in ff_list}
        self.assertIn("services/pyapi/tasks.py", ff_by_file)
        self.assertEqual(ff_by_file["services/pyapi/tasks.py"]["count"], 2)
        self.assertIn("web/app/api/orders/route.ts", ff_by_file)
        self.assertIn("services/goapi/main.go", ff_by_file)
        self.assertNotIn("src/Billing/Comments/CommentOnlyNoise.cs", ff_by_file)
        self.assertNotIn("services/pyapi/views.py", ff_by_file)

        cer = mh["cross_cutting_ceremony"]
        self.assertEqual(cer["manual_transactions"]["file_count"], 2)
        self.assertEqual(cer["manual_auth_checks"]["file_count"], 2)
        self.assertEqual(cer["manual_cache_invalidation"]["file_count"], 2)
        self.assertEqual(cer["manual_locking"]["file_count"], 1)
        self.assertEqual(
            cer["manual_locking"]["top_modules"],
            [{"module": "Billing/Api", "files": 1}],
        )

    def test_markdown_renders_topology_section_without_mutating_repo(self):
        before_files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        proc = self.run_atlas("--cache")
        md = proc.stdout
        after_files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertEqual(before_files, after_files)

        self.assertIn("## Architectural Topology & Runtime Hotspots", md)
        self.assertIn("Infrastructure capabilities (6 manifests scanned):", md)
        self.assertIn("`persistence_orm`", md)
        self.assertIn("`messaging_or_events`", md)
        self.assertIn("Entry points (12 total", md)
        self.assertIn("Dual-write / outbox suspects", md)
        self.assertIn("`src/Billing/Api/InvoicesController.cs`", md)
        self.assertIn("Fire-and-forget / ad-hoc timing hotspots:", md)
        self.assertIn("`src/Billing/Workers/RetryWorker.cs`", md)
        self.assertIn("Cross-cutting ceremony spread:", md)
        self.assertIn("`manual_transactions`: 2 files", md)

    def test_scope_isolation_for_manifests_and_hotspots(self):
        cs_proc = self.run_atlas("--scope", "src/Billing", "--format", "json")
        cs_atlas = json.loads(cs_proc.stdout)
        self.assertEqual(cs_atlas["infrastructure"]["manifests_scanned"], 2)
        self.assertIn(
            "Microsoft.EntityFrameworkCore.SqlServer",
            cs_atlas["infrastructure"]["capabilities"]["persistence_orm"],
        )
        self.assertIn("Dapper", cs_atlas["infrastructure"]["capabilities"]["persistence_orm"])
        self.assertNotIn("prisma", cs_atlas["infrastructure"]["capabilities"]["persistence_orm"])
        self.assertNotIn("zod", cs_atlas["infrastructure"]["capabilities"]["validation"])
        dw_files = {item["file"] for item in cs_atlas["mechanism_hotspots"]["dual_write_files"]}
        self.assertEqual(dw_files, {"src/Billing/Api/InvoicesController.cs"})

        web_proc = self.run_atlas("--scope", "web", "--format", "json")
        web_atlas = json.loads(web_proc.stdout)
        self.assertEqual(web_atlas["infrastructure"]["manifests_scanned"], 1)
        self.assertEqual(web_atlas["infrastructure"]["capabilities"]["persistence_orm"], ["prisma"])
        self.assertEqual(web_atlas["infrastructure"]["capabilities"]["validation"], ["zod"])
        self.assertEqual(web_atlas["infrastructure"]["capabilities"]["resilience"], [])
        self.assertNotIn(
            "FluentValidation.AspNetCore",
            web_atlas["infrastructure"]["capabilities"]["validation"],
        )
        self.assertEqual(
            {item["file"] for item in web_atlas["mechanism_hotspots"]["dual_write_files"]},
            {"web/app/api/orders/route.ts"},
        )

        empty_proc = self.run_atlas("--scope", "docs/empty-scope", "--format", "json")
        empty_atlas = json.loads(empty_proc.stdout)
        self.assertEqual(empty_atlas["infrastructure"]["manifests_scanned"], 0)
        self.assertEqual(empty_atlas["infrastructure"]["absent_capabilities"], [])

    def test_dual_write_false_positives_primary_ctors_and_guardrail_ordering(self):
        self.write(
            "web/lib/httpClient.ts",
            """import axios from 'axios';
export const client = axios.create({ baseURL: '/api' });
export async function send(headers: Headers) {
  headers.delete('x-legacy');
  return fetch('/api/ping', { headers });
}
""",
        )
        self.write(
            "web/lib/webhookVerify.ts",
            """export function verifyWebhook(hasher: any, payload: string) {
  hasher.update(payload);
  return hasher.digest('hex');
}
""",
        )
        self.write(
            "src/Billing/Handlers/PrimaryCtorOrchestrator.cs",
            """namespace Acme.Billing.Handlers;
public sealed class PrimaryCtorOrchestrator(A a, B b, C c, D d, E e, F f) {}
""",
        )
        self.write(".github/workflows/ci.yml", "name: ci\n")
        self.write("eslint.config.mjs", "export default [];\n")
        self.write(".editorconfig", "root = true\n")

        proc = self.run_atlas("--format", "json")
        atlas = json.loads(proc.stdout)

        dw_files = {item["file"] for item in atlas["mechanism_hotspots"]["dual_write_files"]}
        self.assertNotIn("web/lib/httpClient.ts", dw_files)
        self.assertNotIn("web/lib/webhookVerify.ts", dw_files)

        high_di = {item["file"]: item["injected_count"] for item in atlas["high_di_files"]}
        self.assertEqual(high_di["src/Billing/Handlers/PrimaryCtorOrchestrator.cs"], 6)

        configs = atlas["guardrail_toolchain"]["configs"]
        paths = [c["path"] for c in configs]
        roles = {c["path"]: c["role"] for c in configs}
        self.assertLess(paths.index(".editorconfig"), paths.index(".github/workflows/ci.yml"))
        self.assertLess(paths.index("eslint.config.mjs"), paths.index(".github/workflows/ci.yml"))
        self.assertEqual(roles["eslint.config.mjs"], "ESLint linter configuration")
        self.assertEqual(roles[".github/workflows/ci.yml"], "GitHub Actions CI workflow")


if __name__ == "__main__":
    unittest.main()
