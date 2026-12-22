# Changelog

All notable changes for 星波创坊 are recorded here. Historical releases retain their original names.

## Unreleased

- 商品套图增加按槽目标图、独立文案/提示词、显式方案确认、单槽首图、自然语言改稿和按成图版本的 AI 检查。保留原布局、十槽、整套策划及历史下载。
- 保存、切换和查看不调用模型；图解、改写、检查与图片生成分别显式触发。native 成图改字在确认执行后调用图片模型；旧 overlay 本地改字保持原语义。
- 新工作流默认关闭。迁移至 0047 并同步部署兼容的 API、worker、publisher 和 scanner 后，按独立测试环境启用；关闭新入口保留已受理任务和历史。见 [兼容部署与回滚说明](docs/image-sets/REFERENCE_WORKFLOW.md)。
- Adopt the 星波创坊 name and blue star-and-wave logo for the application, browser metadata, and current documentation. The logo has no subtitle.
- Describe the Xiamen Xingbo cross-border commerce use case and distinguish the image-set trial from formal production acceptance.
- Rename settings export files while preserving the existing import format and original license notices.

## 0.1.0 - 2026-05-02

Initial public self-hosted release for ProductFlow. This entry is the durable release record for `v0.1.0`.

### Added

- Single-admin, self-hosted product creative workspace with access-key login and Cookie-session API access.
- Product list, product creation, product detail workbench, source/reference image upload, and controlled download routes.
- ProductFlow workbench DAG for product context, reference images, copy generation, and image generation.
- Persistent workflow nodes, edges, runs, node-run state, failure reasons, startup recovery, and lightweight workflow status polling.
- Copy generation, editable copy fields, copy confirmation, product history, template poster output, and remote image-provider poster output.
- Reference-image single-slot semantics: manual uploads or generated-image fills replace the current slot image while older assets remain in product history/assets.
- Standalone iterative image sessions with durable generation tasks, queue position, retry/failure state, multiple generated candidates, and product attachment.
- Generated image gallery at `/gallery` for saved iterative-image results with source, product, prompt, size, model, and download metadata.
- Runtime settings page for provider/model selection, image sizes, upload limits, retry/concurrency controls, prompt templates, login gate, business deletion switch, and secrets that are not echoed back.
- Docker Compose self-hosting path for PostgreSQL, Redis, FastAPI backend, Dramatiq worker, and nginx-served Web build.
- Release helpers: `just release-dry-run` for safe validation and `just release` for Compose rebuild/start plus health checks.
- Chinese and English public docs for README, PRD, architecture, roadmap, and user guide.

### Release Boundaries

- ProductFlow 0.1.0 is not a hosted SaaS, public registration system, multi-tenant platform, or team-permission product.
- No hosted model accounts, billing, store authorization, automatic ad/listing pipeline, or video-generation workflow is included.
- No published container image, Helm chart, Kubernetes manifest, or cloud deployment package is included in `v0.1.0`.
- Docker volumes are not deleted by release helpers; `docker compose down -v` is only a manual reset command.

### Verification

Release preparation for `v0.1.0` used the lightweight documentation and build gates:

- `just release-dry-run`
- `just backend-test`
- `just web-build`
- `git diff --check`

The production update entrypoint remains `just release`, which should only be run intentionally on the deployment host.
