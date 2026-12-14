# Amazon-like Shopping App — Build and Test Report

**Reviewed:** 14 December 2026  
**Aether workflow:** `40f757d8-d9b9-44ce-ac51-4b25fc477604`  
**Deliverable project:** `054f0af2-134e-4701-aefc-9af8b500ffc5`

## What the workflow produced

A buyer/seller shopping MVP: sellers register and list products; buyers register, browse items, use a browser-local cart, place a demo order, and view order history. The API records orders and reduces stock. It is a learning/demo app; it does not connect to Amazon or process payments or shipping.

## Problems found in the generated archive

The agent workflow itself completed, but its first package was not ready to run. The TypeScript config referenced a missing file, the backend imported SQLAlchemy's `create_all` from the wrong module, the login route referred to a form class from the wrong module, the test fixture used an undeclared SQLModel dependency and a nonexistent `get_session` function, and the generated test configuration did not match the SQLAlchemy app. The UI also used a simulated user role and placeholder cart/seller screens. The required email validation dependency was missing.

## Corrections made

I corrected the app configuration and SQLAlchemy database setup, fixed the FastAPI form import, added authenticated profile and order-history routes, and made login use the actual account role. I wired the cart and seller pages into the router, added account registration and order history screens, updated the test fixture to use an isolated SQLite database, expanded the order-flow tests, declared missing dependencies, completed the TypeScript project config, and fixed the Compose database/API/frontend networking and secrets configuration.

Aether's planner now explicitly asks agents to complete files, align package/import paths and Docker contexts, and use isolated test databases. The packager now resolves parent-relative JavaScript/TypeScript imports and checks referenced TypeScript config files. The test suite's provider mock also now targets the centralized LLM manager.

## Verification

- Frontend production build (`tsc` and Vite): **passed**, 1,445 modules transformed.
- Generated backend tests: **6 passed**.
- Compose configuration and image build: **passed**.
- Docker runtime: Postgres and backend became healthy; the storefront returned HTTP 200 and its API proxy returned `{"status":"ok"}`.
- Demo buyer/seller scenario: both accounts registered; seller created a product; buyer placed a $59.98 demo order; remaining stock changed from 5 to 3; order history returned one order.
- Aether backend regression suite: **180 passed** after adding automatic validation queueing, status history, and approved repair-flow coverage for Python/Vite/Node checks.
- Rebuilt Aether backend readiness: **ready**, SQLite connected.

The demo is available at `http://localhost:13100`; its API docs are at `http://localhost:18100/docs`. The main Aether app remains at `http://localhost:5173`.

The archive records that it was manually corrected after agent generation. It was generated before automatic validator queueing was implemented, so its checks were started manually. New software workflow packages now automatically queue matching Python, Vite, standalone Node, Go, Java, or C#/.NET validation when the isolated runner is enabled. An editor can request a repair proposal and approve or reject it; up to three approved repair candidates can be validated per project, with each proposal based on the latest failed candidate and requiring a fresh approval.

## Isolated validation runner follow-up

The actual corrected Amazon-like archive was submitted through Aether's isolated validation APIs. Python validation passed syntax checks for **8 Python files** and all **6 backend tests** (12 deprecation warnings, no test failures). Vite validation passed TypeScript checking and the production build, transforming **1,436 modules**. A subsequent Vite run also passed, and both results are retained as report versions **v1** and **v2** in Deliverables. Repair support now lets an editor request a bounded AI patch, inspect its diff, and explicitly approve an isolated recheck; the original source ZIP remains unchanged. These checks use fixed offline toolchains; they do not install arbitrary project dependencies or run generated npm scripts. See `docs/validation-runner-v1.md` for isolation and supported-project limits.


