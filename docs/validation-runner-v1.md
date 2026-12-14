# Generated-project validation runner — v1

## What it does

Software workflow packaging automatically queues matching Python, Vite, standalone Node, Go, Java, and C#/.NET validators based on archive contents. The workers detect Python source, Vite apps with `index.html` plus JS/TS source, standalone Node projects with discoverable JavaScript tests, Go modules containing `go.mod` plus `.go` source, Java source, and C# source. Checks are queued only when the isolated runner is enabled. The UI retrieves queued, running, and completed results after refresh and polls while checks remain active. Completed reports are saved as downloadable JSON deliverables.

The Python runner checks Python syntax and runs the archive's existing `pytest` tests. The Vite runner checks JavaScript/TypeScript source with a fixed, preinstalled offline toolchain: it runs TypeScript project compilation when TS files and `tsconfig.json` are present, then runs the Vite production build. The standalone Node runner executes discovered JavaScript tests using Node's built-in `node --test` runner. The Go runner executes `go test -mod=readonly ./...` and `go build -mod=readonly ./...` with module downloads disabled. The Java runner compiles `.java` source offline with `javac`; it does not run JUnit or project code. The C# runner compiles against local .NET reference assemblies; it does not run MSBuild, NuGet restore, xUnit, NUnit, MSTest, or application code. Third-party packages are not installed; projects requiring unprovided libraries can fail compilation.

## Isolation and limits

- Generated tests run in a dedicated container with no network connection and no Aether application source, database, deliverables, or credentials mounted into it.
- Test processes run as an unprivileged user. The container has a read-only root filesystem, no-new-privileges, dropped Linux capabilities except those needed by the worker to drop privileges, and CPU, memory, process-count, temporary-storage, and timeout limits.
- Archives are limited to 25 MB compressed, 80 MB expanded, and 500 entries; unsafe paths and symbolic links are rejected.
- The runner uses a fixed set of preinstalled Python test dependencies. It never runs `pip install` from generated project files. Projects that need unavailable packages will report test failures; the result includes bounded test output.
- The Vite runner uses its own pinned Node toolchain image and a separate worker queue. It never runs generated npm scripts or installs project packages. The Node process runs as an unprivileged user with no network, limited CPU/process/file resources, and a bounded timeout/output. ZIP traversal, symlinks, oversized archives, `node_modules`, and prior `dist` output are rejected.
- The standalone Node runner has its own `network_mode: none` service with a read-only root filesystem, unprivileged test process, bounded CPU/memory/process counts, timeout, and output. It discovers `*.test.js`/`*.spec.js` files or tests inside `test`, `tests`, or `__tests__`; it does not install dependencies or run package scripts.
- The Go runner has its own `network_mode: none` service with a read-only root filesystem, unprivileged compile/test processes, bounded CPU/memory/process counts, timeout, and output. It accepts one Go module per archive and rejects unsafe paths, symlinks, oversized archives, and vendored dependencies.
- The Java runner has its own `network_mode: none` service with a read-only root filesystem, unprivileged compiler, bounded CPU/memory/process counts, timeout, and output. It rejects unsafe paths, symlinks, oversized archives, and archived build output.
- The C# runner has its own `network_mode: none` service with a read-only root filesystem, unprivileged compiler, bounded CPU/memory/process counts, timeout, and output. It rejects unsafe paths, symlinks, oversized archives, and precompiled .NET binaries.
- All six validator services include Docker health checks that verify their worker process remains alive, in addition to automatic container restart policy.
- Results are retained in the shared validation volume for seven days. When the UI receives a completed result, Aether saves an immutable, versioned JSON report in the project Deliverables list and keeps a stable `python-validation-report.json` or `vite-validation-report.json` path pointing to the latest run. The UI's detailed result panel lasts for the active page session; downloadable report history remains in Deliverables.

## API

- `POST /api/v1/projects/{project_id}/validate-python` queues a check (workspace editor permission).
- `POST /api/v1/projects/{project_id}/validate-vite` queues a Vite/TypeScript check (workspace editor permission).
- `POST /api/v1/projects/{project_id}/validate-node` queues standalone JavaScript tests (workspace editor permission).
- `POST /api/v1/projects/{project_id}/validate-go` queues Go tests and build checks (workspace editor permission).
- `POST /api/v1/projects/{project_id}/validate-java` queues offline Java compilation (workspace editor permission).
- `POST /api/v1/projects/{project_id}/validate-dotnet` queues offline C# compilation (workspace editor permission).
- `GET /api/v1/projects/{project_id}/validation/{validation_id}` returns queued, running, passed, failed, incomplete, or unsupported status (workspace reader permission).
- `GET /api/v1/projects/{project_id}/validations` lists active runs and retained completed report versions (workspace reader permission).
- `POST /api/v1/projects/{project_id}/validation/{validation_id}/repair-proposals` asks the configured AI provider for a bounded patch to a failed check (workspace editor permission).
- `GET /api/v1/projects/{project_id}/repair-proposals` lists unexpired proposals awaiting review (workspace reader permission).
- `POST /api/v1/projects/{project_id}/repair-proposals/{proposal_id}/approve` creates a separate repair candidate ZIP and queues it in the isolated validator (workspace editor permission).

## AI repair review gate

Repair is an explicit user action and can consume configured provider quota. The proposal prompt receives bounded failure output and up to 20 source/config files (60,000 characters total); files containing recognized API-key or PII patterns are excluded from context. The model can only propose replacements to files already in that context. Aether displays a unified diff and stores the proposal for up to seven days. It does not queue or run changed code until an editor clicks **Approve & validate repair**. An editor can also reject the proposal; that decision is audit logged, and no changed archive is created. Approval creates a separate candidate ZIP, retains the original source archive, records an audit event, and queues the candidate in the matching network-isolated Python, Vite, Node, Go, or Java worker. If a repaired candidate still fails, a later proposal is based on that failed candidate. Each candidate requires fresh human approval; the original archive is never silently replaced.

## Verification performed

- Aether backend regression suite before Java wiring: **187 passed** after adding Google-only provider metadata and Go validator queue/API coverage.
- After Java wiring, the complete backend suite passed **188 tests** (see the project traceability report for the current run).
- The C# queue/API regression test passes in the focused suite; the live C# sample compiled successfully with the isolated worker.
- After adding C# queue/API coverage, the complete backend suite passed **189 tests**.
- Frontend TypeScript/Vite production build: **passed**.
- Local and production Docker Compose configurations: **parsed successfully**.
- The real API-to-worker path passed a synthetic two-test project. One test also verified that generated tests run as a non-root user, cannot read the validation queue, and cannot make an outbound network connection.
- The corrected Amazon-like project passed the isolated Python check: **8 Python files passed syntax checks and all 6 backend tests passed**.
- The same project passed the isolated Vite/TypeScript check: the TypeScript check and production build passed, transforming **1,436 modules**. A synthetic Vite project also confirmed that build configuration runs as a non-root user and cannot read the worker queue. Both worker containers use Docker `network_mode: none`.
- Repair regression confirms a patch remains a preview until editor approval, duplicate requests do not duplicate provider calls, and changed source is queued only after approval.
- A temporary standalone Node project passed one built-in test through the live API and isolated Node worker; its project and deliverables were removed afterward.
- A temporary Go module passed its test and build through the live shared queue and isolated worker. The Go service uses a no-network container and a dedicated executable scratch tmpfs so `go test` can run its compiled test binary; normal `/tmp` stays `noexec`.
- A temporary Java source file compiled successfully through the live shared queue and isolated Java worker; this verifies compilation, not JUnit behavior.
- A temporary C# source file compiled successfully through the live shared queue and isolated .NET worker; this verifies compilation only.
- Automatic detection and queueing tests cover matching Python/Vite/standalone Node/Go archives and skip unmatched archives; the validation-history API test verifies queued and completed statuses.

## Next stages

1. **Language coverage:** six language names across Python, JavaScript/TypeScript, Go, Java, and C#/.NET are now detected by isolated workers. Java and C# perform compilation only; running their test frameworks remains future work.
2. Add controlled dependency installation and broader test execution only after defining a dependency and supply-chain policy. Repair proposals are already bounded to three approved candidates per project; each candidate requires a fresh editor approval and is based on the latest failed candidate.
