# Dependency CVE Scan

- Status: **SCAN COMPLETED**
- Scanned at: `2026-12-12T06:54:30.019804+00:00`
- Interpreter: `/home/ghost/Test/AeigisTrade/.venv/bin/python`
- Method: `python -m pip_audit`
- Command: `/home/ghost/Test/AeigisTrade/.venv/bin/python -m pip_audit --format json`
- Summary: 4 finding(s) across the installed dependencies

## Findings

| Package | Version | ID | Fix versions | Aliases |
|---|---|---|---|---|
| orjson | 3.13.0 | PYSEC-2026-4404 | none listed | GHSA-gxwc-9pfr-x84p, CVE-2026-111186 |
| orjson | 3.13.0 | PYSEC-2026-4405 | none listed | CVE-2026-111189, GHSA-xx49-6mph-j9xm |
| orjson | 3.13.0 | PYSEC-2026-4403 | none listed | CVE-2026-111182, GHSA-8w9h-qcf8-jg86 |
| orjson | 3.13.0 | PYSEC-2026-4406 | none listed | CVE-2026-120506, GHSA-x24x-6cph-g679 |

## Details

- `orjson==3.13.0` `PYSEC-2026-4404`: When `orjson.dumps()` serializes a list or tuple in its default compact format, strings can consume the space reserved for subsequent numbers. In release builds, the serializer writes those numbers without checking how much space remains in the output buffer.  An attacker who controls the contents of the list or tuple can trigger a heap buffer overflow that crashes the process or exposes data from an earlier request in the returned JSON. Depending on the heap layout, subsequent use of a corrupted object can allow arbitrary code execution.
- `orjson==3.13.0` `PYSEC-2026-4405`: `orjson.loads()` reads the buffer address and length of a C-contiguous `memoryview` without checking whether the view has been released. If an application passes a released view after its backing storage has been freed, the decoder reads from freed memory. This can crash the process or expose data from another request if the allocator has reused the memory for that request.
- `orjson==3.13.0` `PYSEC-2026-4403`: `orjson.loads()` caches JSON object keys by a 64-bit hash. When two keys have the same hash, the decoder reuses the cached key without comparing the strings.  An attacker can supply a colliding key to make the decoder assign a value to the wrong field in the same document or in a later request handled by the same process. This can hide or overwrite a field used for authorization and bypass access controls, even if the application verifies a signature over the original JSON bytes.
- `orjson==3.13.0` `PYSEC-2026-4406`: When `orjson.dumps()` serializes nested arrays in its default compact format, the array contents can exhaust the space reserved for the closing brackets. In release builds, the serializer can then write `]` past the end of the output buffer and corrupt the heap.  Versions 3.10.6 through 3.13.0 are affected on all platforms. In the 3.8.x series, only the following PyPI wheels are affected.  - macOS and glibc-based Linux (manylinux), 3.8.4 through 3.8.9 - musl-based Linux (musllinux), 3.8.4 through 3.8.6 - Windows, 3.8.4 and 3.8.6
