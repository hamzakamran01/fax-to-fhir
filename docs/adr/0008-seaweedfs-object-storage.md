# ADR 0008: SeaweedFS for local object storage

- Status: accepted
- Date: 2026-12-05
- Deciders: Hamza Kamran

## Context

The PRD names MinIO for local S3-compatible storage. As of December 2026 the MinIO community repository states it is no longer maintained, and the `minio/minio` image is no longer available on Docker Hub. We need a maintained, permissively licensed S3-compatible store that runs as one container.

## Decision

- Use **SeaweedFS** (`chrislusf/seaweedfs:4.56`, Apache-2.0) in single-container `server -s3` mode for local development and the demo.
- The S3 identity file is rendered from environment variables at container start, so no credential is committed.
- A one-shot `s3-init` service creates the bucket.
- Application code depends only on the S3 API via boto3 (`ObjectStore` Protocol), so production uses Amazon S3 with KMS encryption unchanged.

## Alternatives considered

- **MinIO (last community release, or AIStor Free)**: unmaintained or a different license and distribution model.
- **Garage**: good, but AGPL-3.0 and needs a layout bootstrap step.
- **RustFS**: Apache-2.0 and promising, but younger.
- **LocalStack S3**: fine for tests, heavier, and its free tier has changed over time.

## Consequences

- One more image to track with Dependabot.
- SeaweedFS's S3 compatibility covers our needs (put, get, head, list, multipart); integration tests in Phase 1 verify them.
