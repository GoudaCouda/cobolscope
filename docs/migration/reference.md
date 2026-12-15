# First migration measurements

## Data dictionary

The reference CLI generated JSON for all 48 fields in TEST-COMPLEX-LAYOUT on Windows x64. The two independent sets each started a new Python process 30 times with the application cache disabled. All 60 processes exited successfully. Every output matched the compiler-derived layout and had the same complete JSON fingerprint. The measured operation includes interpreter startup, native parsing, model construction and disk output. It excludes verification and compression.

| Metric | Set C | Set D |
| --- | ---: | ---: |
| Median elapsed | 1,435.92 ms | 1,443.09 ms |
| Median absolute deviation | 16.87 ms | 22.91 ms |
| Maximum elapsed | 1,506.21 ms | 2,285.48 ms |
| Median sampled CPU | 1,296.88 ms | 1,265.63 ms |
| Median sampled process-tree RSS | 74,657,792 B | 74,252,288 B |
| Largest sampled RSS | 76,431,360 B | 76,087,296 B |
| JSON bytes | 105,550 | 105,550 |
| Gzip level 1 bytes | 11,986 | 11,986 |

The median gap is 0.50%. The 2.29 second observation is retained. Its cause is unknown. CPU is a sampled lower bound and is excluded from performance gates. The process monitor polls at about 10 ms intervals, so short-lived processes, final CPU time and memory peaks can be missed. The OS filesystem cache was uncontrolled. Host activity was not independently recorded. These are local measurements. No candidate has been timed.

## Proposed decision for the first component

[The approved limits](budgets.json) apply only to this command and machine. Require the upper 95% paired bootstrap bound for candidate/reference median time to be at most 1.03. This leaves roughly twice the larger relative median absolute deviation. Throughput uses the inverse ratio for the same single-program operation and adds no independent evidence. Allow 5% relative sampled RSS headroom and an 80 MiB absolute maximum, about 10% above the highest observation. Require no increase in JSON bytes for the same schema. A deliberate schema change needs separate review of output semantics and size. Exact field identity, source spans, widths, duplicate counts and full reviewed JSON equality take precedence over speed. Require 30 alternating pairs. An inconclusive result stays undecided pending the registered larger repeat. Record deviations before revising any threshold.

The project owner approved these limits on 2026-12-14 before candidate measurements. A candidate also needs independent holdout evidence and repeatable correctness checks on additional real inputs. The frozen seed commitment alone cannot qualify a release.

## Inputs and independent evidence

[Workloads](workloads.json) capture original file hashes, normalized copies, observed parser outcomes, strict receipts and the verified product fingerprint. Two freezes produced identical manifests. Normalization follows the existing NIST column-seven handling. Strict FIXED parsing accepted 456 of 459 normalized programs. SM101A, SM202A and SM206A produced syntax diagnostics. Bank of Z accepted 21 of 31. Nine inputs lacked copybooks and BANKDATA produced a syntax diagnostic. These are observed outcomes of the pinned parser. They do not certify standards conformance. The ten Bank rejections are enumerated in the existing native suite.

The original aa5ed8b checkout remains isolated at build/ref-1a. Commit 4cc0755 corrects repeated PERFORM returns independently. The old graph reference must be labelled accordingly. For a post-fix comparison qualify that checkout separately. Reproduce the original by checking out aa5ed8b in a clean reference directory and following the strict parser instructions in the README. A fresh qualification has its own tool and receipt hashes. Preserve the existing evidence and review any new manifest before timing.

The harness runs from the project root with the normal project and test dependencies plus psutil. The freeze was taken using Python 3.13.7. The timed harness is at 66a6010. Reference input hashes include actual checkout line endings. Replaying on a different host or with different checkout bytes requires a new identified reference.

```powershell
python -m tests.harness.migration_corpus --freeze --out build/migration/check.json
python -m tests.harness.migration_runner --mode baseline --case layout --out build/migration/new-layout
python -m tests.harness.migration_report --mode baseline --input docs/migration/evidence/layout-c
python -m tests.harness.migration_report --mode baseline --input docs/migration/evidence/layout-d
```

The [first](evidence/layout-c/raw.jsonl) and [second](evidence/layout-d/raw.jsonl) measurement archives retain every observation. Only absolute paths in the command arguments were replaced with portable labels. Their summaries were recomputed and matched the original raw logs. The local originals under build/migration/layout-c and layout-d have SHA-256 hashes d394df97b50ec7b28d7cbd9ae86b0fa65b4b6e7fa32954a197520ce9b1af9214 and 90f999d2d3122ff7e556a723fd2b170f37e7b586cd29a65e2af0239a5c13622c respectively.

Earlier sets A and B under build/migration used polling for process completion and included temporary setup. They are superseded. C and D use a blocking process wait independent of resource sampling. Each archived set has a distinct SHA-256 registered in budgets.json.

## Wider checks

The 20-program Bank of Z main folder and generated 100- and 1,000-program workloads produced complete program rosters and nonempty graph and dictionary artifacts. The generator checks field names, lengths and statement counts. The scenario does not independently validate every call target. The current generator uses unique program names with repeated local field names. Cross-directory duplicate program identities need a separate case.

Chromium 151, Firefox 153 and WebKit 26.5 opened the static portal, filtered programs, inspected a dictionary, loaded the optional parser over local HTTP, imported a program and copybook, and reopened the downloaded ZIP from disk with external network access blocked. During development an incorrect status selector, relative file URL and collapsed sidebar caused harness failures. Firefox required a browser launch outside the sandbox. One WebKit run failed to navigate a local URL in simulated offline mode. Rechecking with explicit network blocking passed. Retain the failed attempts under build/migration. No browser percentile is claimed.

Capacity, holdout, full multi-engine responsiveness, cache and portfolio performance limits remain separate from the first dictionary budget. Retain the Python implementation until the applicable checks and migration reviews are complete.

## First native comparison

Commit a42d87b matched all 48 dictionary rows in every [alternating pair](evidence/layout-native-1/raw.jsonl). The registered report passed elapsed time, throughput, sampled RSS and total output size across 30 pairs. The medians below describe this Windows host and command only.

| Metric | Frozen Python | Rust a42d87b |
| --- | ---: | ---: |
| Elapsed | 1,549.31 ms | 182.22 ms |
| Programs per second | 0.645 | 5.488 |
| Sampled peak RSS in bytes | 74,280,960 | 19,529,728 |
| All output bytes | 105,550 | 59,619 |
| Dictionary bytes alone | 61,862 | 59,619 |

The ratio of median times was 8.50. Python wrote two additional files and used Windows line endings. Rust emitted pretty JSON with LF. The total output reduction mostly reflects the omitted files. See STAGE2-001 in the [ledger](ledger.md). The original raw log under build/migration/layout-native-1 has SHA-256 3ded81425d1cf3c51c68f6a28a1fe4efdadfefeb4a6f62577eae00e09d76e78d. Only absolute argv paths were replaced in the archive. Verify with the following command.

~~~sh
python -m tests.harness.migration_report --mode paired --input docs/migration/evidence/layout-native-1
~~~

These results apply exclusively to the exact-match comparison commit. The separately approved STAGE2-002 results follow below. Run the untimed comparison from the repository root with the qualified reference available.

~~~sh
cargo test --release --locked
cargo build --release --locked
python -m tests.harness.native_dictionary target/release/cobolscope.exe
~~~

## Corrected native dictionary · 2026-12-15

All [30 alternating pairs](evidence/layout-corrected-1/raw.jsonl) passed the four registered limits. The Rust code at 35e0cfb was built with cargo build --release --locked --offline. Commit 1d7d424 registered the corrected comparison before measurement. Each run validated the compiler-derived layout and the full JSON fingerprint assigned to its side. The 14-program check also passed on all 597 fields with only the [approved differences](ledger.md).

| Median | Frozen Python aa5ed8b | Rust 35e0cfb |
| --- | ---: | ---: |
| Elapsed | 685.12 ms | 85.32 ms |
| Programs per second | 1.46 | 11.72 |
| Sampled peak RSS in bytes | 73,902,080 | 18,546,688 |
| All output bytes | 105,550 | 59,667 |

The ratio of median times was 8.03 within this run. Both commands were substantially faster than during the previous session on the same registered host. The cause is unknown. Avoid comparing absolute times across sessions. The Rust workflow writes only JSON. Python also writes the source and parser IR. The highest sampled candidate RSS was 19,513,344 bytes. Sampling can miss short peaks. This result covers one 48-field export, with no claim about batch capacity, browser speed or release readiness.

The local raw log in build/migration/layout-corrected-1 has SHA-256 25a26c5daff28e2ad1ece9f1311a4eea93534fdca37ee87e7bf9dbeab522235b. Only absolute command paths were replaced in the archive. To verify the archive or collect a fresh run with the qualified reference on the registered host, use the following commands.

~~~sh
python -m tests.harness.migration_report --mode corrected --input docs/migration/evidence/layout-corrected-1
python -m tests.harness.migration_runner --mode corrected --case layout --candidate target/release/cobolscope.exe --out build/migration/fresh-corrected
~~~
