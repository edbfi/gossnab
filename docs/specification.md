# Gossnab: specification

| | |
|---|---|
| Status | Council-reviewed in three rounds, revised with the owner's decisions of 2026-12-22 (18.1), then extended with project setup, CI and releases (15.4 to 15.7) and reviewed again in four rounds. The structure rules (15.3), the Docker plan (15.8) and the release process were reviewed in a last council before implementation |
| Date | 2026-12-22 |
| Licence | AGPL-3.0-or-later |
| Runtime | Python 3.15, managed with `uv` |
| Verified against | CLIProxyAPI commit `fb3ba1e`, official catalogs commit `a918a02`, `edbfi-ci` commit `5ee93b4`, uv 0.14.0 |

**MUST**, **SHOULD** and **MAY** have their RFC 2119 meanings. Requirement IDs such as `ADM-3` are stable but not always in numerical order; tests refer to them. Statements about other systems are marked **[V]** when verified in source, data or official documentation on the date above, and **[A]** when assumed.

---

## 1. Purpose

CLIProxyAPI (CPA) learns which models exist from two JSON catalogs that its maintainers edit by hand. When a provider releases a model, CPA users wait for that edit.

Gossnab is a small self-hosted service that CPA reads *instead of* the official catalogs. It serves the official catalogs plus carefully derived entries for models that have been released but not listed yet. When the official entry arrives, Gossnab's entry disappears.

The name comes from the Soviet State Committee for Material and Technical Supply.

### 1.1 Why it is worth having

Official coverage is uneven. On 2026-12-22, using the rules in section 7 **[V]**:

| CPA section | Released since 2026-10-01 but not listed |
|---|---|
| `gemini` | `gemini-4-carbon`, `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-helium` |
| `aistudio` | `gemini-4-neon`, `gemini-helium` |
| `copilot` | `kimi-k3.1-pro`, `gpt-6.3-astra` |
| `google-ultra` | `gemini-helium` |
| `claude`, `vertex` | none |

Hydrogen had been missing from `gemini` for 40 days. Claude models are usually listed within a day or so.

### 1.2 Goals

- **G-1** Make newly released models usable in CPA within about ten minutes of public metadata appearing, when CPA management access is configured.
- **G-2** Never override an official entry.
- **G-3** Avoid making CPA worse than it would be with the official catalogs. If Gossnab is unsure about a model, it leaves it out. The remaining cost of a wrong guess is bounded (3.4).
- **G-4** Treat Claude, Gemini API, AI Studio, Vertex, Google AI Ultra, Copilot and Codex as first-class, and make sure Antigravity keeps working at its best (7.1).
- **G-5** Work with no configuration and no secrets for everything except Codex and immediate reloads. Those need CPA management access, and Codex discovery then works without further setup.
- **G-6** Explain itself: for any candidate model, say whether it was added and why.

### 1.3 Non-goals

- Proxying inference, storing provider credentials, or managing CPA.
- Correcting official entries, including stale ones.
- Pricing, benchmarks or recommendations.
- Proving that an account can use a model, except for Codex plans.
- A web interface, a database, multiple replicas or a plugin system.
- Adding models for Kimi, xAI or Meta. Their official sections pass through unchanged (D-6).
- Changing which models a client application offers (3.7).
- Judging how operators use their provider accounts with CPA. Gossnab serves catalogs for whatever CPA supports.
- Serving `devin_models.json`. CPA should keep its default for that catalog.

---

## 2. Terms

| Term | Meaning |
|---|---|
| **Official general catalog** | CPA's `models.json`: an object whose keys are sections and whose values are lists of entries |
| **Official client catalog** | CPA's `codex_client_models.json`: templates telling the Codex client how to use each model |
| **Section** | One list in the general catalog, such as `gemini` or `codex-pro`. CPA picks a section by credential type |
| **Metadata source** | Public model metadata, currently models.dev |
| **Candidate** | A model in a metadata source or in Codex evidence that might be added to a section |
| **Addition** | An entry Gossnab generated and published |
| **Donor** | An official entry for the same model ID in a sibling section |
| **Snapshot** | The last accepted copy of a source |
| **Evidence** | What connected Codex accounts report they can use |

---

## 3. What CPA requires

These facts drive the design. All are **[V]** in CPA's source unless marked.

### 3.1 Fetching

| Aspect | Behaviour |
|---|---|
| Settings | `models.catalog` and `models.codex-catalog`, each an HTTP(S) URL or absolute path |
| Schedule | At start, then every 3 hours, on a source change, or on a management refresh |
| Limits | 30 s per URL; 8 MiB per document |
| Request | Plain GET. No validators, authentication or custom headers |
| Accepted status | Exactly 200 |
| Failure | Keeps the last valid copy **in memory**. No retry before the next cycle. A custom source never falls back to the official one |
| After a CPA restart | Uses the catalog embedded in its binary until a fetch succeeds |
| Home mode | Never loads the general catalog, so Gossnab's general catalog has no effect there |
| Proxy | Fetches go through CPA's global `proxy-url` if set, which can break access to a LAN address |

### 3.2 General catalog

- CPA rejects the **whole file** if any section it knows contains a null entry, an empty ID, a duplicate ID (compared after trimming, case-sensitive) or a wrongly typed field.
- A missing or empty section is accepted with a warning and **removes those models**. Two exceptions exist (`meta`, `google-ultra`).
- Unknown sections and fields are ignored. `gemini-cli` is present in the official file but this CPA version does not read it.
- Reordering a section counts as a change and re-registers that provider's credentials.
- Sections CPA reads: `claude`, `gemini`, `vertex`, `aistudio`, `codex-free`, `codex-team`, `codex-plus`, `codex-pro`, `copilot`, `kimi`, `antigravity`, `xai`, `meta`, `google-ultra`. This spec calls them the **consumed sections**.
- CPA also still decodes a legacy `devin` section, which the official file no longer has **[V]**. If present, Gossnab validates it like a consumed section. It may always be missing or empty, and never gets additions.

**Typed fields.** CPA decodes these fields into fixed types, and one wrong type rejects the whole file **[V]**. Gossnab MUST check every one, in every consumed section:

| Type | Fields |
|---|---|
| String | `id`, `object`, `owned_by`, `type`, `display_name`, `name`, `version`, `description` |
| Integer, 64-bit signed | `created`, `inputTokenLimit`, `outputTokenLimit`, `context_length`, `max_completion_tokens` |
| Boolean | `supports_web_search`, `supports_decisions` |
| List of strings | `supportedGenerationMethods`, `supported_parameters`, `supportedInputModalities`, `supportedOutputModalities` |
| Object `thinking` | integers `min`, `max`; booleans `zero_allowed`, `dynamic_allowed`; string `disable_type`; lists of strings `levels`, `modes` |
| Object `native_capabilities` | booleans `web_search`, `tool_search`; other members of any type are allowed |
| Object `config` | object `override_header` with string values |

An integer is written without a fraction or exponent. `null` is accepted for any typed field and means absent **[V]**. CPA also accepts it inside a list, as an empty string; Gossnab does not. Inside `override_header` both accept it. Fields outside this table are not checked.

CPA matches field and section names without regard to case, and refuses more than 10,000 levels of nesting **[V]**. Gossnab therefore treats a name that differs from a known one only in case as invalid: in an entry it holds the section, and as a section name it rejects the document. In the client catalog CPA reads numbers as floats, so `272000.0` counts as an integer there **[V]**.

This is not theoretical. On 2026-12-22 an official commit contained duplicate `claude-opus-5-6` and `claude-sonnet-5-6` entries for several minutes, making the file invalid for CPA **[V]**.

### 3.3 Fields that change behaviour

| Field | Effect |
|---|---|
| `id` | Routing key and upstream model name |
| `type` | Provider family used to validate reasoning settings |
| `max_completion_tokens` | For Claude, also the default and ceiling for `max_tokens` on translated requests, so too high can cause upstream errors. For Gemini it caps `maxOutputTokens`, so too low cuts answers short |
| `thinking` | If absent, CPA **strips** the client's reasoning settings. `levels` lists accepted efforts; `min`/`max` allow token budgets; `zero_allowed` means it can be disabled; `dynamic_allowed` means automatic is accepted |
| `native_capabilities.web_search` | Three states: true, false, or absent for unknown |

Other fields mainly affect listings.

### 3.4 Cost of a wrong addition

CPA routes to any listed model. If the provider rejects it as unknown, that model is suspended on that credential for 12 hours; for a 401, 402 or 403 it is 30 minutes. Other models are unaffected. A wrong addition is therefore a visible, bounded annoyance.

### 3.5 Sections with live discovery

- **`antigravity`:** CPA asks each account for its live list, publishes models missing from the static section, and drops static entries the account lacks. A Gossnab addition can never enable a model. It could only replace good live metadata with worse data.
- **`copilot`:** CPA publishes only models that appear in **both** the static section and the account's live list. An addition can therefore enable a model, and one the account lacks is ignored. CPA also takes limits, modalities and most reasoning settings from the live list. Before an account's first discovery, CPA may briefly use the static entry alone, but only for models it ships a compatibility profile for.

### 3.6 Codex client catalog

- It must be non-empty, with unique slugs, the required strings, valid integer limits and reasoning levels that include the default (see `CLI-2`).
- It is looked up by model ID for every provider, not only for Codex accounts.
- It does not make a model available. Models without a template use a generic one derived from `gpt-5.5`, or from the first template if that is absent.

### 3.7 Clients with their own model list

A catalog decides what CPA can route and list. It cannot change a client that ignores the server's list.

One known case matters here: Google's `agy` command, also used through ACP by editors, when it runs in Gemini API key mode with a custom base URL. In version 1.6.2 it made no model list request at all and offered a built-in list without `gemini-helium` **[V, tested against a local stand-in server]**. Google tracks this as [antigravity-cli issue 2708](https://github.com/google-antigravity/antigravity-cli/issues/2708).

A custom model in the client's own `settings.json` did send requests for `gemini-helium` from the command line, but did not appear over ACP **[V]**. CPA must still know the model for such a request to be routed, which is what Gossnab provides for Gemini API keys. The README SHOULD explain this, so that a missing entry in a client's picker is not mistaken for a catalog problem: if CPA's own model list contains the model, Gossnab has done its part.

---

## 4. Principles

- **P-1 Official wins.** Official entries are published unmodified, in their official order, ahead of additions.
- **P-2 Fail towards official.** Any doubt about a candidate removes the candidate, not the official data.
- **P-3 Contain damage.** One bad record affects one record. One bad section affects one section.
- **P-4 The catalog is a pure function.** Building takes snapshots, evidence, configuration and a time, and returns documents and a report. It does no I/O.
- **P-5 Availability over freshness.** Once Gossnab has a good catalog, no upstream failure stops it from serving.
- **P-6 Unknown stays unknown.** Gossnab omits what it cannot support with evidence, rather than guessing.
- **P-7 Least contact with accounts.** Account access can be switched off, is read-only and infrequent, and leaves no identifiers on disk.
- **P-8 One responsibility per unit.** Every package, module and function has one purpose and one reason to change. The structure in 15.3 makes this concrete.

---

## 5. Architecture

```mermaid
flowchart LR
  subgraph Sources
    O["Official catalogs"]
    M["models.dev"]
    A["Codex accounts through CPA (optional)"]
  end
  O --> S["Snapshots"]
  M --> S
  A --> E["Evidence"]
  S --> B["Build (pure)"]
  E --> B
  C["Configuration"] --> B
  B --> V["Validate as CPA would"]
  V --> P["In-memory publication"]
  P --> H["HTTP"]
  P --> N["Ask CPA to reload (optional)"]
```

### 5.1 Processes and tasks

- **ARC-1** Gossnab MUST run as one worker process with one asyncio event loop. Extra workers would duplicate polling and disagree with each other. Granian adds a supervisor process that owns the socket and runs no Gossnab logic **[V]**.
- **ARC-2** Each source has its own polling task. One builder task waits for a change **or for the next deadline returned by the previous build**, coalesces changes arriving within 2 seconds, and builds. Deadlines are Codex evidence expiry, Ultra confirmation expiry (`ULT-3`) and a future release date becoming valid. They MUST work even when polling has stopped. One notifier task handles CPA reloads. HTTP handlers only read the current publication.
- **ARC-3** The builder MUST replace the publication by assigning one immutable object, so a request never sees a half-updated state.
- **ARC-4** An unexpected exception in a task MUST be logged with its traceback, and the task restarted after a delay growing from 1 second to 5 minutes. It MUST NOT stop the server or other tasks. The task is reported as failing until it completes a cycle.
- **ARC-5** On SIGTERM, tasks are cancelled, in-flight writes finish or are abandoned safely, and the process exits within 10 seconds. Gossnab's own cleanup gets 5 of them. Only a write that is still running may take longer; Granian kills the worker when the 10 seconds are over. The Compose example allows 20 seconds before Docker kills the container.
- **ARC-7** Granian starts the worker as a new process that imports the application again **[V]**, so objects created by the command line do not reach it. `gossnab serve` validates the configuration first, for a clear error, then passes only the resolved file path to the worker in `GOSSNAB_CONFIG`. The worker loads it again. The key MUST NOT appear in process arguments.
- **ARC-8** If the worker dies or fails to start, the supervisor MUST exit with a non-zero status, so that whatever supervises Gossnab can restart it. In the image that is s6, inside the container. Granian does this when respawn is off **[V]**.
- **ARC-6** Building SHOULD take under 250 ms on the reference ARM board. If measurement shows otherwise, run it in a thread.

### 5.2 Startup

1. Load and validate configuration, then prepare and lock the storage directory (`STO-6`, `STO-8`). Any error exits with a clear message and a non-zero status.
2. Load snapshots and evidence. A corrupt or unreadable file is logged, renamed with a `.corrupt` suffix and ignored.
3. If the official general snapshot is usable, build and serve immediately.
4. Start polling. Sources are checked at once, not after their first interval. The first Codex pass waits (`CDX-17`).
5. When the first live poll of every **public** source in 6.1 has finished or failed, and the build that includes the results is published, request one CPA reload if management access is configured (`NTF-2`).

Until an official document is available, its endpoint returns 503. Gossnab MUST NOT serve a partial or invented base, because CPA would treat missing sections as removals.

---

## 6. Sources

### 6.1 Common rules

- **SRC-1** Every request MUST have a total deadline and a cap on **decompressed** bytes, enforced while streaming.
- **SRC-2** Redirects MUST be treated as errors.
- **SRC-3** Gossnab MUST store the `ETag` with the snapshot it describes and send `If-None-Match`. The official catalogs, their mirror and models.dev answered 304 in testing **[V]**. The Ultra page sends no validator and is fetched in full, about 23 KB.
- **SRC-4** Failures are retried after 1, 2, 5 and then every 10 minutes, or the source's own interval if that is shorter. `Retry-After` is honoured up to 1 hour. Every wait has ±10% jitter, but only upwards for `Retry-After`, which is the least the server asks for.
- **SRC-5** A failed or rejected fetch MUST leave the current snapshot unchanged. Snapshots do not expire.
- **SRC-6** The user agent is `gossnab/<version>`. It MUST NOT contain user or host details.
- **SRC-7** Official documents MUST be valid UTF-8 JSON without duplicate object keys, NaN or Infinity. Otherwise the fetch is rejected. For models.dev, the last of any duplicate keys wins.
- **SRC-8** Management responses are capped too: 4 MiB for credentials, 16 MiB for a proxied call, 1 MiB for a refresh.

| Source | URL | Interval | Deadline | Size cap |
|---|---|---|---|---|
| Official general | `https://raw.githubusercontent.com/router-for-me/models/refs/heads/main/models.json` | 5 min | 25 s | 8 MiB |
| Official client | same directory, `codex_client_models.json` | 5 min | 25 s | 8 MiB |
| Official mirror | `https://models.router-for.me/<file>` | see below | 25 s | 8 MiB |
| models.dev | `https://models.dev/api.json` | 5 min | 45 s | 32 MiB |
| Ultra model page | `https://aistudio.google.com/docs/google-ai-plan-in-other-apps.md` | 60 min | 25 s | 1 MiB |
| Codex version | `https://registry.npmjs.org/@openai%2fcodex/latest` | 60 min, Codex module only | 15 s | 1 MiB |

The mirror served identical bytes in testing **[V]**, but its ETag differs. The mirror is tried when 3 fetches of a file from the primary have failed in a row, or at once when there is no snapshot, and only while the primary keeps failing. This avoids switching to an older copy because of a brief outage. A document that arrives but is rejected does not count as a failed fetch, because the mirror may be older than what is served. An ETag MUST only be sent to the host that issued it; after accepting mirror content, the next primary request carries none. The mirror is always fetched in full, as this is rare.

models.dev is currently 7.4 MB of JSON, about 600 KB compressed **[V]**. Only the needed providers are decoded.

### 6.2 Accepting the official general catalog

- **OFF-1** The document MUST be a JSON object. Otherwise the fetch is rejected.
- **OFF-2** Each consumed section is validated independently against the rules in 3.2. A section that fails is **held**: the previously accepted section stays in use and the reason is reported. It is released when upstream becomes valid.
- **OFF-3** If a consumed section that previously had entries becomes missing or empty, or has lost more than half of at least 8 entries compared with the accepted copy, it is held. Entries are compared by ID, so replacing most of them counts as losing them. It is accepted by the first successful fetch at least 24 hours after the hold began, if upstream still says so. Time alone never releases a hold. This protects against accidents without blocking a real decision.
- **OFF-4** A document **fetched while no snapshot exists** has nothing to compare with, so it is judged as a whole: every consumed section MUST be valid, and all except `meta` and `google-ultra` MUST be non-empty. CPA handles those two safely when empty **[V]**. Otherwise the fetch is rejected and the endpoint stays unavailable (503), so CPA keeps what it has. After 24 hours in which documents were rejected only for empty sections, measured in memory and separately for the primary and the mirror, empty sections are accepted. Invalid documents never are, and one starts the 24 hours again. Without this, a section retired by the maintainers would block every new installation.
- **OFF-5** Unknown sections and fields MUST be passed through without loss, including integer precision.
- **OFF-6** While any section is held, Gossnab MUST send no `If-None-Match` for that document. Keeping either the old or the new validator could produce a 304 that hides a recovery.
- **OFF-7** The start of a hold is saved with the snapshot. It does not move while the section stays unacceptable, even if its content changes, with one exception: when an invalid section becomes valid but falls under `OFF-3`, the 24 hours begin then. An invalid section is held without a time limit.
- **OFF-8** All state from one accepted document (sections, holds, validator) is written as one file, so a crash cannot leave a mixture. If held and new sections together would exceed 8 MiB, the accepted sections and validator stay unchanged and only the holds are saved. A hold that `OFF-3` was about to end stays, with its original start, because its section was not replaced; the next fetch that fits then ends it. A hold on a section that has recovered ends in any case. A stored snapshot can then always be served, and the 24 hours of `OFF-3` still run.

### 6.3 Accepting the official client catalog

- **CLI-1** The document is accepted or rejected as a whole. A rejected document leaves the previous one in use.
- **CLI-2** It MUST satisfy CPA's rules: a non-empty `models` list; unique trimmed `slug`; non-empty `slug`, `display_name`, `description`, `base_instructions`, `minimal_client_version`, `visibility` and `default_reasoning_level`; integers with `0 < context_window <= max_context_window` and `priority >= 0`; non-empty unique efforts that include the default; and a boolean `supports_reasoning_effort_updates` when present.

### 6.4 Accepting models.dev

- **MET-1** Providers used: `anthropic`, `google`, `google-vertex` and `github-copilot`. Others are ignored without being fully parsed.
- **MET-2** A provider that is missing, malformed, empty or without any valid model is held at its previous copy until it recovers, and `OFF-6` applies. If there is no previous copy, its sections have no automatic additions. Other providers still update. If no provider is usable, the fetch is rejected.
- **MET-3** Each model is validated separately, including that its output limit does not exceed its context. An invalid record is skipped and reported; it MUST NOT block its neighbours.
- **MET-4** Record keys MUST equal the record's `id`.
- **MET-5** The fields used are:

  | Path under `<provider>.models.<id>` | Type | Required |
  |---|---|---|
  | `id`, `name` | string | yes |
  | `release_date` | string, `YYYY-MM-DD` | yes |
  | `limit.context`, `limit.output` | positive integer | yes |
  | `modalities.input`, `modalities.output` | list of strings | yes |
  | `status` | string | no |
  | `reasoning` | boolean | no |
  | `reasoning_options` | list of objects with `type`: `effort` (with `values`, a list of strings), `toggle`, or `budget_tokens` (with `min` and `max`; ignored unless 0 ≤ `min` ≤ `max`) | no |

  Unknown fields and unknown option types are ignored, and `null` in an optional field means absent. Strings are limited to 200 characters, or 50 inside lists, lists to 20 items, and a provider to 500 valid models.
- **MET-6** The snapshot stores only the needed providers and an extraction version. If the extraction version changes, the stored ETag is ignored.

models.dev is community-maintained (MIT-licensed). It is good evidence that a model exists, but not proof, so section 7 is strict.

### 6.5 Accepting the Ultra model page

Google AI Ultra in third-party apps offers a short, fixed list of models, which Google publishes on one documentation page. CPA cannot ask Google for this list. The page is therefore used as **confirmation**: it can allow a candidate, but never supplies metadata.

- **ULT-1** The confirmed IDs are all inline code spans in the Markdown, outside fenced blocks and other code spans, that match the whole Google ID pattern in 7.2, ignoring the word exclusions. On 2026-12-22 this gave exactly the six models Google lists, including all five official entries **[V]**.
- **ULT-2** A page is accepted only if it is UTF-8 text and contains at least one ID that is currently official in `google-ultra`, or any ID while that section is empty. Otherwise it has probably moved or changed format. The previous list then stays in use, and after 6 hours like for every source, `ultra_page_stale` is reported. The page is only read once an official general catalog is there to judge it by.
- **ULT-3** The list stops confirming anything 7 days after its last successful check. After a restart, the 7 days start again. This is a build deadline (`ARC-2`).
- **ULT-4** Without a usable list, the section has no automatic additions. Official entries are not affected.

---

## 7. Adding models

### 7.1 Policy per section

| Section | Mode | Metadata provider | Reason |
|---|---|---|---|
| `claude` | automatic | `anthropic` | Limits and effort levels matched all 10 official entries released since June 2026 **[V]** |
| `gemini` | automatic | `google` | Largest gap; static list |
| `aistudio` | automatic | `google` | Same API model IDs; static list |
| `vertex` | automatic | `google-vertex` | Static list; only `gemini-*` IDs |
| `copilot` | automatic | `github-copilot` | CPA checks each addition against the live account |
| `codex-*` | evidence only | connected accounts | Access depends on plan (section 8) |
| `antigravity` | official only | – | CPA discovers live models itself (3.5) |
| `google-ultra` | automatic, with confirmation | `google` | Static list. An ID must also be on Google's Ultra page (6.5) |
| `kimi`, `xai`, `meta` | official only | – | Out of scope for now: models.dev output limits disagreed with 6 of 6, 6 of 7 and 4 of 6 shared official entries **[V]** |
| `gemini-cli` and unknown | official only | – | Not read by CPA |

**Antigravity support** means keeping CPA's own mechanism intact. CPA asks each signed-in account for its live model list, publishes new models from it, and builds plain names such as `gemini-4-neon` from the effort variants **[V]**. Gossnab passes the official section through untouched, because it adds useful details such as web search support. New Antigravity models therefore appear without Gossnab, for the accounts that have them.

Gossnab MUST NOT query Antigravity accounts or generate entries for this section. An entry could not enable a model, could replace better live data, and a query would only repeat what CPA already does. M2 checks this path with a real account (Q-6).

### 7.2 Admission rules

For automatic sections, rules are applied in this order. The first failure decides the reported reason.

| ID | Rule | Reason code |
|---|---|---|
| **ADM-1** | The record has a valid ID, name, positive integer context and output limits with output ≤ context, and modality lists | `invalid_record` |
| **ADM-2** | The ID is not already an official ID in that section | `official` |
| **ADM-3** | The ID is not excluded by configuration. Excluding a plain name also excludes the same name with a date or `-latest` | `excluded` |
| **ADM-4** | It is not an alias of an official ID or the reverse: equal after removing a trailing `-YYYYMMDD` or `-latest`. If candidates are aliases of each other, only one continues: the plain name, else the newest date, else `-latest`. This looks at candidates that pass `ADM-1` to `ADM-3`, and later rules do not bring an alias back | `alias` |
| **ADM-5** | `status` is absent or `beta` | `status` |
| **ADM-6** | `release_date` is a full date, on or after the section's `released_after`, and at most one day in the future | `release_date` |
| **ADM-7** | Input includes `text`, and output is exactly `text` | `modality` |
| **ADM-8** | The ID matches the section's pattern | `id_pattern` |
| **ADM-9** | For `google-ultra`: the ID is confirmed (6.5) and the official section is not empty. When it is empty, CPA uses a built-in list **[V]**, which any entry would switch off | `not_confirmed`, `official_empty` |
| **ADM-10** | It is among the 10 newest remaining candidates of the section, by `release_date` descending, then `id` ascending | `limit` |

**ID patterns**

| Section | Pattern |
|---|---|
| `claude` | `^claude-[a-z0-9]+(-[a-z0-9]+)*$` |
| `gemini`, `aistudio`, `vertex`, `google-ultra` | `^gemini-[a-z0-9]+([.-][a-z0-9]+)*$`, with none of these as a whole dash-separated word: `latest`, `embedding`, `tts`, `live`, `audio`, `image`, `banana`, `omni`, `robotics`, `transcribe`, `computer`, `research`, `decision`, `customtools` |
| `copilot` | `^[a-z0-9]+([.-][a-z0-9]+)*$` |

`preview` is allowed, because Google often ships important models only as previews and the official catalog lists them.

**ADM-6 default.** `released_after` is `2026-10-01` for every section. A fixed date keeps old, deliberately omitted models out without making additions vanish as they age. It can be changed per section.

**Official removals are not remembered.** An ID that leaves an official section becomes an ordinary candidate again. Absence alone does not say why a model is missing: `gemini-4-carbon` was removed from `gemini` minutes after it was added, with the message "keep gemini-4-carbon in vertex catalog only", yet it was added to `aistudio` three days later and Google lists it for the Gemini API **[V]**. Honouring only removals that Gossnab happened to observe would also make two installations disagree. The operator can use `exclude`, and `/status` shows every addition. See D-3.

**ADM-10** limits the damage of a bad bulk edit upstream.

### 7.3 Manual models

The operator can add a model in two ways:

```toml
# Take metadata from a provider Gossnab already reads
[[models]]
section = "vertex"
id = "gemini-helium"
from = "google"

# Describe it in full, using CPA's field names
[[models]]
section = "gemini"
id = "gemini-example-5"
entry = { display_name = "Gemini Example 5", context_length = 1048576, max_completion_tokens = 65536, thinking = { levels = ["minimal", "low", "medium", "high", "xhigh"] } }
```

- **MAN-1** Each item has `section`, `id` and exactly one of `from` or `entry`. Two items with the same section and ID are a startup error.
- **MAN-2** `from` names one of the providers in `MET-1`. The record must pass `ADM-1`; the other rules do not apply. The entry is built as in 7.4, for the target section.
- **MAN-3** `entry` accepts the fields in the 3.2 table except `id`. `context_length` and `max_completion_tokens` are required. `display_name` defaults to the ID, modalities to `["text"]`, and the remaining fields as in 7.4. Unknown fields and wrong types are startup errors.
- **MAN-4** A manual model replaces an automatic addition with the same ID. An official entry replaces both; the manual one is then reported as `official`, so stale configuration is visible.
- **MAN-5** If a `from` record is missing or invalid at run time, that model is skipped and reported as `not_found` or `invalid_record`. It MUST NOT affect other models or official data.
- **MAN-9** `enabled = false` for a section stops its automatic additions only. Its manual models stay.
- **MAN-6** Items are allowed for every automatic section and for `codex-*`, which accept `entry` only. Items for any other section are rejected at startup with an explanation.
- **MAN-8** Manual models for `google-ultra` are skipped and reported as `official_empty` while the official section is empty (`ADM-9`). They need no confirmation.
- **MAN-7** `exclude` does not apply to manual models. Listing the same ID in both is a startup error.

### 7.4 Building an entry

Values come from the first source that has them.

1. **Donor.** If the same ID is official in a sibling section, its limits, input modalities, display name and `thinking` are used, except that `vertex` never takes `thinking` from a donor (`THK-6`). Older entries express limits as `inputTokenLimit` and `outputTokenLimit`; these are the fallback when `context_length` or `max_completion_tokens` is absent. Donor order: `gemini` ← `aistudio`, `vertex`; `aistudio` ← `gemini`, `vertex`; `vertex` ← `gemini`, `aistudio`; `google-ultra` ← `gemini`, `aistudio`, `vertex`. Other sections have no donors.
2. **Metadata.** Otherwise the models.dev record is used.

Donors matter because sources disagree. models.dev lists 32,768 output tokens for `gemini-4-carbon` under `google` and 65,536 under `google-vertex`; the official entries use 65,536, and Google's model page says 64K **[V]**. A donor supplies metadata only. It is never a reason to add a model, and it does not transfer `native_capabilities`.

| Field | Value |
|---|---|
| `id` | Model ID |
| `object` | `model` |
| `created` | `release_date` at midnight UTC, as a Unix timestamp |
| `owned_by`, `type` | `claude`: `anthropic`, `claude`. `gemini`, `aistudio`, `vertex`: `google`, `gemini`. `google-ultra`: `google`, `google-ultra`. `copilot`: `copilot`, `copilot`. `codex-*`: `openai`, `openai` |
| `display_name` | Donor, else record |
| `description` | Same as `display_name`. Copying upstream prose would cause a reload whenever someone rewords it |
| `name` | `gemini`, `aistudio`, `google-ultra`: `models/<id>`. `vertex`: `<id>`. Otherwise omitted |
| `context_length`, `max_completion_tokens` | Donor, else record limits. The output is never more than the context |
| `thinking` | See 7.5 |
| `supportedInputModalities` | Donor, else record. Limited to `text`, `image` for `claude` and `copilot`, or `text`, `image`, `audio`, `video` for Google, and emitted in that order |
| `supportedOutputModalities` | `["text"]` |

- **BLD-1** Fields without a supported value MUST be omitted, not set to null.
- **BLD-2** `native_capabilities.web_search` MUST be omitted from automatic additions. The official project requires exact-model evidence for it, and absence means unknown.
- **BLD-3** Generated entries carry no Gossnab-specific field. Provenance belongs in the report.

### 7.5 Reasoning settings

Wrong values break requests, while missing values silently disable reasoning control. The rules follow public metadata closely. They apply when no donor supplied `thinking`.

- **THK-1** `levels` comes from the record's `effort` option, in its order, keeping only `minimal`, `low`, `medium`, `high`, `xhigh` and `max`. For `copilot`, `none` is kept as well, because CPA reads it there as "can be disabled" **[V]**.
- **THK-2** `zero_allowed` is true if the record has a `toggle` option or lists the effort `none`. Otherwise it is false.
- **THK-3** For `claude`, `dynamic_allowed` is true when `levels` is present. All 10 recent official entries agree **[V]**. For other sections it is omitted, so CPA turns "automatic" into a fixed level.
- **THK-4** Outside the Google sections, if the record has no usable effort but has a `budget_tokens` option with integer `min` and `max`, those are used instead.
- **THK-5** If nothing usable exists, `thinking` is omitted. Unless the record says `reasoning: false`, the report notes `thinking_unknown`.
- **THK-6** Without a donor, Google sections get `levels` and `zero_allowed` only. If there are no levels, `THK-5` applies. Google's cloud migration guide for Helium says a thinking budget returns HTTP 400 there **[V]**, and official Vertex entries for Hydrogen and Neon use levels only. Official `aistudio` and `gemini` entries do include a budget range, which is why every Google section except `vertex` accepts it from a donor.

Known limit: `claude-sonnet-5-5` officially has `zero_allowed: true` with a special `disable_type` that public metadata does not express. Under these rules it would get `false`, which makes CPA use the lowest level instead of failing. That is the safe direction.

### 7.6 Merging and order

- **MRG-1** Each section is the official list, unchanged and in order, followed by additions sorted by release date ascending, then ID ascending. Entries without a date come last, by ID.
- **MRG-2** The same inputs MUST produce identical bytes.
- **MRG-3** Before publication, the complete document MUST pass the same validation used for official input, and fit within 8 MiB.
- **MRG-4** Every addition is validated on its own before merging, and a faulty one is skipped and reported. If the merged document still fails, or making the additions fails in any other way, Gossnab MUST build again without additions, publish that, and report a build error. If even that fails, the current publication stays.

---

## 8. Codex module

Enabled by default, and active as soon as CPA management access is configured. `enabled = false` under `[codex]` switches it off. Without management access it stays inactive, which is not an error. It is the only part that touches accounts, so Gossnab MUST log at startup whether it is active and how to switch it off.

### 8.1 Why it needs evidence

Codex access depends on the subscription plan and is not in public metadata. An addition also needs a client template, whose instructions only the Codex service provides. Connected accounts are the only source for both.

### 8.2 Plans and tiers

CPA maps plans to sections as follows **[V]**. Gossnab MUST use the same mapping.

| Plan | Section |
|---|---|
| `free` | `codex-free` |
| `plus` | `codex-plus` |
| `team`, `business`, `go` | `codex-team` |
| anything else | `codex-pro` |

- **CDX-18** Plans are compared after trimming and ignoring case, as CPA does. The credentials list shows the plan from the login token, but CPA prefers a plan stored with the credential **[V]**. The two can differ after a plan change, and the API does not reveal it. The result can be evidence counted for the wrong tier. The cost is bounded by 3.4, and the documentation MUST mention it.
- **CDX-1** An account whose plan is missing from the credentials list is not asked and does not count. CPA may treat it as Free or Pro, and Gossnab cannot tell which. It is reported as `codex_plan_unknown`. The cost is bounded by 3.4.

### 8.3 Collecting evidence

Every hour, and once at startup (wire formats are in Appendix A):

1. `GET {cpa}/v8/management/credentials`. Keep accounts that can be asked: `provider` is `codex`, `disabled` is false, `status` is not `disabled`, `requires_sign_in` is not true, `use_siwc` is not true, `account_type` is not `api_key`, and `auth_index`, account ID and plan are present. An account that is merely cooling down still counts.
2. For each account, `POST {cpa}/v8/management/requests/api-call` asking CPA to perform:

   ```text
   GET https://chatgpt.com/backend-api/codex/models?client_version=<version>
   Accept: application/json
   Authorization: Bearer $TOKEN$
   Chatgpt-Account-Id: <account id>
   ```

   CPA substitutes the token, so Gossnab never sees it. CPA's own model-fetching tool sends the same kind of request **[V]**. It answers the same without the headers that name a client, so Gossnab sends none **[V]**. The account ID is sent because an account can have several workspaces.
3. Validate the answer: outer status 200, inner status 200, and a `models` list.

Rules:

- **CDX-17** The first pass starts once an official client snapshot exists and, with `client_version = "auto"`, the first npm lookup has finished or failed. Later rules need both.
- **CDX-2** The provider URL is a constant. It MUST NOT be configurable or derived from any response, because CPA would send a real token to whatever URL Gossnab names. CPA's relay follows redirects and reads the whole answer, which Gossnab cannot prevent **[V]**. This is accepted because the URL is a fixed OpenAI address.
- **CDX-3** At most 3 requests run at once, each limited to 20 seconds, within 120 seconds for the pass. Unfinished accounts are incomplete.
- **CDX-4** An account is **complete** only with a valid answer. Anything else, including 401 and 403, is **incomplete**, and the log gives the reasons without naming an account. A 401 may only mean that CPA has not refreshed an expired token yet.
- **CDX-5** An account **confirms** a model when it is in the answer, `visibility` is `list`, `available_in_plans` includes the account's plan, the slug matches `^[a-z0-9]+([._-][a-z0-9]+)*$` and is absent from the official client catalog, neither `allow_only_codex_cloud_agent_orchestrator` nor `allow_only_chatgpt_workspace_executor` is true, and the template passes `CLI-2`.

### 8.4 From evidence to additions

For each tier:

- **CDX-6** With no accounts left after filtering, its evidence is dropped at once and nothing is added.
- **CDX-7** If every account is complete, the tier's evidence becomes the models confirmed by **all** of them.
- **CDX-8** If any account is incomplete, no new model is accepted. Existing evidence is kept only for models that every complete account still confirms.
- **CDX-9** Evidence expires 24 hours after the tier's last fully complete pass. A stored time in the future counts as now. That time is stored with the evidence after each such pass, so a restart does not extend it.
- **CDX-10** If the credentials request itself fails, all tiers count as incomplete.
- **CDX-19** Stored evidence is ignored while the module is inactive.

A model is added to a tier when the evidence confirms it, it is not official in that section, it is not excluded for it, and it is among the first 10 by ID. A model whose template is withheld does not use up a place.

**Only models without an official client template qualify.** An official template means the maintainers know the model and chose its tiers. `gpt-5.5` still has a visible template for every plan, although it was removed from all Codex sections in October **[V]**; without this rule, Gossnab would bring it back.

Two gaps are accepted. API keys and accounts skipped in step 1 are also served from these sections, and Gossnab does not check them.

### 8.5 Entries and templates

The client template is appended to the client catalog after all official templates, ordered by slug.

**Both catalogs agree.** Every build applies these rules again to stored evidence, using the current official documents:

- **CDX-20** Evidence for a slug that now has an official template is ignored. Its additions disappear from every tier in the same build.
- **CDX-21** A general entry is added only if its template is published in the same build. A withheld template withholds the entries too. Manual `codex-*` entries are exempt: they have no template, and CPA uses its generic one.
- **CDX-22** The reverse is not required. If the general entry becomes official first, Gossnab keeps publishing the template while a tier where the model is official and not excluded still confirms it. In all other cases, a template without a selected addition is not published, because CPA would apply it to that model ID everywhere. For `gpt-6.3-astra`, the official template arrived about four hours after the general entry **[V]**.
- **CDX-23** If the merged client catalog fails `CLI-2` or exceeds 8 MiB, both catalogs are built again without any Codex additions, and `build_failed` is reported.

Template rules:

- **CDX-11** A template field is published only if it also occurs, with the same JSON type, in at least one current official template. The check is recursive for objects; objects in lists are compared with objects in the same official list. This removes unexpected fields without a hand-maintained list. List items of a type that no official list has there are dropped too, and so is an object inside a template that lacks a member which all official ones in that place have. `upgrade` and `availability_nux`, which hold promotional messages, are always set to `null`. They MUST NOT be left out: CPA's source notes that Codex rejects the **entire** catalog if they are missing **[V]**. If a field is `null` in every official template, a different type is replaced by `null` instead of being dropped. Where all official numbers are integers from 0 to 2³²−1, only such a number has the same type, because Codex reads most numbers into integer types.
- **CDX-24** After that filtering, at every build, these fields MUST be present: those in `CLI-2`, `apply_patch_tool_type`, `tool_mode`, `use_responses_lite`, `supports_reasoning_effort_updates`, `upgrade`, `availability_nux`, `shell_type`, `supported_in_api`, `support_verbosity`, `experimental_supported_tools`, `supports_parallel_tool_calls`, `truncation_policy` with `mode` and `limit`, a `description` for every reasoning level, and `model_messages` with a non-empty string `instructions_template`. `visibility` MUST be `list`. Otherwise the template is withheld and reported as `template_incomplete`. The list comes from CPA's source and from the types of the Codex client, which rejects the whole model list if a field without a default is missing or has a value it does not know **[V]**. Fields that the client decodes into fixed types MUST therefore match those types, such as `shell_type` and `truncation_policy.limit`. The types are those of the current client. `supports_parallel_tool_calls` is an exception: only versions up to 0.147 need it, which is the oldest version checked. Requiring every field that official templates share would be too strict: it would have blocked `gpt-6.3-astra`, which arrived without a field all others had **[V]**.
- **CDX-12** After that filtering, the accounts of one pass must agree, across all tiers. The template from the newest pass that returned the slug replaces older ones everywhere. If two accounts in a pass return different templates for a slug, whether they confirm it or not, it is withheld and reported as `template_mismatch`. It stays withheld until every account is complete and those that return it agree, or until 24 hours have passed since the last difference. An account that did not answer may disagree too, so a template on which all had agreed is not replaced while one of the slug's tiers is incomplete. A difference could mean account-specific content.
- **CDX-16** Before anything is stored or published, every key and string in a template, including the slug, is searched for the identifiers of all listed credentials: account ID, email, `auth_index`, `id` and `name`. The search ignores case and skips identifiers shorter than 6 characters. A match withholds the model. The report gives only the code `identifier_found`, never the slug or the match, and keeps it at least until the next pass in which every account is complete.

The general entry is derived from the template:

| Field | Value |
|---|---|
| `id`, `display_name`, `description` | `slug`, `display_name`, `description` |
| `object`, `owned_by`, `type` | `model`, `openai`, `openai` |
| `context_length` | `context_window` |
| `max_completion_tokens` | `max_output_tokens` from the unfiltered answer, if it is an integer above 0 and at most `context_window`, and all accounts that returned one agree; else omitted |
| `thinking.levels`, `thinking.modes` | Efforts, with `ultra` and `persistent` going to `modes` |
| `supportedInputModalities` | Template values limited to `text`, `image`, `audio` |
| `supportedOutputModalities` | `["text"]` |
| `native_capabilities.web_search` | `supports_search_tool` when boolean. The official project uses the same evidence |

Applied to the 44 official Codex entries, this matched 40 on levels, 43 on modes, 44 on web search and 30 on context length **[V]**. Context differs because maintainers sometimes list larger per-plan limits. The template value was lower in 11 of the 14 mismatches and higher in the other 3, all for `gpt-6.1-sol`. No template currently states an output limit.

### 8.6 Client version

The service may hide models from old clients, so the version matters.

- **CDX-13** The version is, in order: the configured `client_version`; the latest stable `@openai/codex` version on npm, which is stored in case npm cannot be reached after a restart; or the highest `minimal_client_version` in the official client catalog. Gossnab reads npm metadata only and MUST NOT download or run the package.
- **CDX-14** Only `MAJOR.MINOR.PATCH` with plain numbers is accepted, since the value goes into a URL.

---

## 9. Telling CPA to reload

Without management access, CPA picks up changes within 3 hours. With it, changes arrive in seconds.

- **NTF-1** After the published bytes change, and once the startup reload of `NTF-2` has been attempted, Gossnab sends `POST {cpa}/v8/management/models/refresh`, at most once a minute, with a 120-second deadline.
- **NTF-2** It also sends one refresh after every Gossnab start (5.2). CPA may have started first and fallen back to its embedded catalog. An unchanged catalog causes no re-registration in CPA **[V]**, so this is cheap.
- **NTF-3** Success is judged from `catalogs.catalog.refreshed`, and from `catalogs["codex-catalog"].refreshed` as well when the Codex module is active. The HTTP status is not used, because CPA returns 502 if any catalog fails, including ones Gossnab does not serve.
- **NTF-4** Failures are retried after 1, 2, 5 and then every 15 minutes. Only the newest publication matters; older pending ones are dropped. A new publication does not wait for the next retry, only for the minute of `NTF-1`, and starts these times again. One that arrives during a reload causes another.
- **NTF-5** The response names each catalog's source. If a catalog checked by `NTF-3` is `skipped`, or its source is an official URL, CPA is not reading from Gossnab. This is reported as `cpa_not_configured` and not retried until the next publication or restart, unless CPA failed to read the other catalog from Gossnab, which is retried as in `NTF-4`. Only the scheme, host and port of a URL are logged or shown, because even a path may hold a secret. File paths are not shown. CPA's own error texts are not shown either, because they can quote a URL.

### 9.1 Protecting the management key

CPA blocks an IP address for 30 minutes after 5 failed logins without a success in between **[V]**.

- **KEY-1** These rules concern the status of CPA's own answer. A 401 inside a proxied answer comes from the provider and only makes that account incomplete. After a 401 from CPA, Gossnab MUST cancel other management calls and make no more until the key changes or it restarts. This applies to reloads and the Codex module together.
- **KEY-5** All management work goes through one lock: a reload or a Codex pass, never both. A Codex pass starts with the single credentials request, which proves the key before any parallel calls. At most 3 calls can then be in flight, below CPA's limit of 5 even if the key is changed mid-pass.
- **KEY-2** A 403 usually means that remote access is off or the address is blocked. It is not counted as a failed login **[V]**. Gossnab waits 35 minutes before trying again, even if the key changes.
- **KEY-3** A 404 means the API is unavailable: no management key is set in CPA, Home mode is on, or the version is too old. Gossnab retries hourly.
- **KEY-4** A key file is reread before each group of calls, so rotation needs no restart. One pass uses one key throughout. While calls are stopped, the file is reread every minute without contacting CPA. A missing, empty or invalid file never leads to a request, because CPA counts a request without a key as a failed login **[V]**.

---

## 10. HTTP interface

| Path | 200 body | Not ready |
|---|---|---|
| `/models.json` | General catalog | 503 |
| `/codex_client_models.json` | Client catalog | 503 |
| `/health` | Short state | 503 |
| `/status` | Full report | always 200 |

- **WEB-1** Every path supports GET and HEAD. Litestar answers 405 to HEAD on a plain GET handler **[V]**, so both methods must be declared. HEAD returns the same headers, including the right `Content-Length`, and no body.
- **WEB-2** Catalog responses are pre-built bytes with `Content-Type: application/json`, `Cache-Control: no-cache` and a strong `ETag` derived from the SHA-256 of the content.
- **WEB-3** Conditional requests are not implemented. CPA sends no validators and treats 304 as an error, so it would be unused code. The `ETag` still identifies a revision.
- **WEB-4** Other methods return 405 and other paths 404, with short JSON bodies. This includes OPTIONS, which Litestar otherwise answers with 204 **[V]**. A 405 carries `Allow: GET, HEAD`. Litestar ignores repeated and trailing slashes, so `/status/` is `/status`; that is harmless. API documentation routes are disabled.
- **WEB-5** Every response carries `Link: <source URL>; rel="source"` to satisfy section 13 of the AGPL. The URL is configurable for modified versions.
- **WEB-6** There is no authentication, since CPA cannot send any. The default bind address is `127.0.0.1`.

### 10.1 `/health`

```json
{ "status": "ok", "general": true, "client": true, "problems": [] }
```

`status` is `starting` (503) until the general catalog is available, then `ok` or `degraded` (both 200). A degraded service still serves a good catalog, so it must not be restarted by an orchestrator. `problems` holds stable codes such as `official_stale`, `section_held`, `metadata_stale`, `ultra_page_stale`, `storage_failed`, `cpa_key_unusable`, `cpa_auth_rejected`, `cpa_unreachable`, `cpa_not_configured`, `codex_incomplete`, `codex_plan_unknown`, `codex_withheld`, `build_failed` and `task_failing`. `cpa_unreachable` covers every failed reload that is not one of the other three `cpa_` codes, including a 403, a 404 and a catalog that CPA could not read; `/status` gives the reason. A source is stale after 6 hours without a successful check, and models.dev also when one provider has been held that long.

### 10.2 `/status`

`/status` answers "why is this model there, or not there?" It includes:

- version, revision ETags, and time of the last change;
- per source: last check, last success, next check, state and a short error;
- held sections and providers, with reason and time;
- withheld Codex models, with reason (no slug for `identifier_found`);
- additions: section, ID, origin (`metadata`, `manual`, `codex`), donor section, release date and notes such as `thinking_unknown`;
- rejected candidates **released on or after `released_after`**, or without a readable date, with reason code;
- manual models that are superseded or failing;
- management and Codex state: when accounts were last asked and will be asked again, the stated client version, and until when the oldest evidence counts.

It MUST NOT include secrets, account identifiers, account counts per plan, or raw upstream error bodies.

---

## 11. Configuration

Gossnab runs without a configuration file. The file is TOML, given by `GOSSNAB_CONFIG` or `--config`.

```toml
[server]
host = "127.0.0.1"
port = 8318
source_url = "https://github.com/…"   # set this if you run a modified version

[storage]
directory = "/var/lib/gossnab"         # default: see CFG-8

[log]
level = "info"
format = "text"                        # or "json"

[cpa]                                  # optional: immediate reloads
url = "http://cpa:8317"
key_file = "/run/secrets/cpa_key"

[codex]                                # active when [cpa] is configured
enabled = true                         # false switches it off
client_version = "auto"

[sections.gemini]                      # automatic sections; codex-* accept only exclude
enabled = true
released_after = 2026-10-01
exclude = ["gemini-4-carbon"]
```

| Environment variable | Overrides |
|---|---|
| `GOSSNAB_HOST`, `GOSSNAB_PORT` | `[server]` |
| `GOSSNAB_DATA_DIR` | `[storage] directory` |
| `GOSSNAB_CPA_URL` | `[cpa] url` |
| `GOSSNAB_CPA_KEY`, `GOSSNAB_CPA_KEY_FILE` | The key or its file |
| `GOSSNAB_CODEX_ENABLED` | `[codex] enabled` |

- **CFG-1** Order of precedence: environment, file, defaults. `--config` wins over `GOSSNAB_CONFIG`.
- **CFG-2** Unknown keys, wrong types and contradictions are startup errors naming the exact key.
- **CFG-9** `host` is an IP address, because Granian does not accept names or interface suffixes such as `%eth0` **[V]**. File paths must not be empty.
- **CFG-3** A key written directly in the TOML file is rejected. Use a key file or the environment variable, not both.
- **CFG-4** A key is stripped of one trailing newline. A key in the environment variable that is blank, has more than one line or contains characters that cannot be printed is a startup error. An unusable key *file* is not: it may appear or be corrected later, so it is reported as `cpa_key_unusable` and handled by `KEY-4`. A CPA URL without a key or key file, or the reverse, is a startup error.
- **CFG-5** The CPA URL must be HTTP(S), without user info, query or fragment. A path prefix is allowed. Plain HTTP is accepted only for loopback, private and carrier-grade NAT addresses, host names without a dot (but not bare numbers, which resolvers read as IPv4 addresses), and names ending in `.local`, `.lan`, `.internal` or `.home.arpa`. Anything else needs HTTPS, because the key gives full control of CPA.
- **CFG-6** Intervals, deadlines and size caps are constants, not settings. Add a setting only when a real need appears.
- **CFG-8** The default storage directory is `$XDG_STATE_HOME/gossnab`, or `~/.local/state/gossnab` when that variable is unset, empty or relative, as the XDG specification requires. The image sets `GOSSNAB_DATA_DIR=/config/data` and `GOSSNAB_HOST=0.0.0.0`. A fixed `/var/lib` default would stop an ordinary user from starting Gossnab without configuration (`G-5`, `STO-6`).
- **CFG-7** Configuration is read at startup only. SIGHUP is ignored, because Granian would answer it by starting a worker that reads the file again while the supervisor keeps the old settings **[V]**. Changing it needs a restart, which takes about a second and causes no gap in CPA.

### 11.1 Command line

| Command | Purpose |
|---|---|
| `gossnab serve` | Run the service |
| `gossnab check` | Validate configuration, fetch public sources once, print additions and rejections. It ignores stored snapshots, writes nothing and does not contact CPA. Exits non-zero if the result would be invalid |

---

## 12. Security, privacy and licensing

### 12.1 Threats

| Threat | Mitigation |
|---|---|
| models.dev is wrong or compromised | Strict rules, per-section cap, no executable content, official data untouched, operator exclusions |
| An official file is broken | Per-section holds; validation identical to CPA's |
| Management key leaks | Never logged or shown; sent only to the configured CPA URL; no redirects |
| Tokens sent to the wrong host | Constant provider URL (`CDX-2`) |
| Oversized or endless responses | Streaming size caps and total deadlines |
| Catalog reachable by others | Loopback by default; read-only; contains only public data and, with Codex on, client templates |

CPA's management key gives full control of CPA, and CPA has no restricted key **[V]**. The documentation MUST say so, recommend a key file, and explain that Gossnab works without one.

### 12.2 Privacy

- **PRV-1** Account IDs, `auth_index`, emails and file names stay in memory for the duration of one pass. They MUST NOT be stored, logged or shown.
- **PRV-2** Stored Codex evidence contains only tiers, confirmed models, templates, validated output limits, times, slugs on which accounts disagreed, and whether `CDX-16` withheld a model.
- **PRV-4** The README explains that the Codex module makes one read-only request per account every hour through CPA, and how to switch it off.
- **PRV-3** No telemetry. Gossnab contacts only the hosts in section 6.1 and the configured CPA.

### 12.3 Licensing

Gossnab is licensed under **AGPL-3.0-or-later** (D-1). Contributions are accepted under the same licence. `WEB-5` covers the source offer to network users, and 15.4 the packaging details.

The official catalogs repository has no licence file **[V]**. Gossnab MUST NOT include copies of it in its source, tests, packages or images. It fetches the files at run time. Test data is synthetic. models.dev is MIT-licensed; attribute it in the README.

---

## 13. Storage

```text
<directory>/
  official-general.json    accepted sections, holds, ETag
  official-client.json     accepted document, ETag
  ultra.json               confirmed IDs from Google's page
  metadata.json            needed providers, holds, extraction version, ETag
  codex.json               tier evidence and time of last complete pass
  codex-version.json       last version of the Codex client from npm
  gossnab.lock             held while Gossnab runs
```

- **STO-1** Published catalogs are not stored. They are rebuilt from snapshots at startup, so there is no second copy to disagree.
- **STO-2** Each file has a format version. An unknown version is treated as corrupt. Loading checks structure and the rules in 3.2, `CLI-2` or `MET-5`, but not `OFF-3` or `OFF-4`: content accepted once stays accepted after a restart.
- **STO-3** Writes go to a temporary file in the same directory, are flushed and `fsync`ed, then moved into place with `os.replace`, followed by an `fsync` of the directory. Leftover temporary files are removed at startup.
- **STO-4** Files are written only when their content changes, to spare SD cards. Hold times and the time of the last complete Codex pass are content. The time of the last successful check of a public source is not; it is kept in memory.
- **STO-5** Files are created with mode 0600.
- **STO-6** If the directory is not writable at startup, Gossnab exits with an error. If a later write fails, it continues in memory and reports `storage_failed`.
- **STO-8** `gossnab serve` holds an exclusive lock on the directory while it runs, and exits with an error if another process has it. The lock is on the empty file `gossnab.lock`, which stays there. It ends with the process, however that ends. `gossnab check` does not use the directory and takes no lock. Granian lets two servers share one port **[V]**, so the port does not stop a second instance.
- **STO-7** Deleting the directory while Gossnab is stopped is always safe. It loses holds and Codex evidence.

---

## 14. Failure behaviour

| Situation | Result |
|---|---|
| Official source down | Serve the last snapshot; try the mirror; `official_stale` after 6 hours |
| Official file has a duplicate in `claude` | `claude` held; every other section updates |
| Official `gemini` becomes empty | Held for 24 hours, then accepted |
| models.dev down | Existing additions stay |
| Google's Ultra page moves or changes format | Existing Ultra additions stay for 7 days, then disappear. Official entries stay |
| One models.dev record is malformed | That model is skipped; others are added |
| A model disappears from models.dev | Its addition is removed at the next build |
| A manual model is incomplete | Skipped and reported; everything else is unaffected |
| CPA down | Catalog keeps updating; the newest reload is retried |
| Gossnab restarts while CPA is down | Codex evidence is restored and stays valid until it expires |
| One Codex account times out | Its tier gains nothing new and keeps still-confirmed models for up to 24 hours; other tiers are unaffected |
| A Codex account needs a new login | It is skipped, so it does not block its tier |
| Management key rejected | Stop until the key changes. Existing Codex additions still expire on time |
| CPA starts before Gossnab | CPA uses its embedded catalog until Gossnab's startup refresh |
| Same, without management access | CPA stays on its embedded catalog for up to 3 hours. Documentation recommends starting Gossnab first |
| Disk full | Continue in memory; `storage_failed` |

---

## 15. Technology

### 15.1 Choices

| Concern | Choice | Reason |
|---|---|---|
| Language | CPython 3.15, standard build | JIT and free threading bring nothing to an I/O-bound service |
| Web framework | Litestar `>=2.25,<3` | Owner's preference; see below |
| Server | Granian 2.8, ASGI, one worker | Tested on 3.15 with clean shutdown |
| HTTP client | aiohttp 3.14 | Streams the body as it arrives; httpx 0.29 delivered a decompression bomb as one 50 MB chunk. Gossnab decompresses gzip itself, because aiohttp reported a truncated body as complete **[V]** |
| JSON and validation | msgspec 0.23 | Partial decoding of models.dev peaked at 25 MB in 4 ms, against 64 MB and 70 ms for the standard library |
| Configuration | `tomllib` with msgspec | No extra dependency |
| Logging | Standard `logging` with a small JSON formatter | No extra dependency |

**Is a web stack needed?** Something must serve HTTP, because CPA reads a URL. Four read-only routes use little of Litestar, and it costs about 23 MB more memory than Starlette on the same server (80 MB against 57 MB idle on x86-64). That is acceptable on boards with 1 GB or more. The recommendation is to use Litestar and Granian as preferred, and to keep every other package free of framework imports (`STR-7`), so that replacing them stays a small job.

`gossnab serve` starts Granian through its Python API, `granian.server.Server`, with `interface=ASGI`, `workers=1`, `runtime_threads=1`, `loop=asyncio`, `websockets=False`, `workers_kill_timeout=10` and an application factory. Its default interface is not ASGI, so that setting is required. Worker respawn stays off (`ARC-8`).

### 15.2 Python practices

- `asyncio.TaskGroup` and `asyncio.timeout` for concurrency. Where a task must be waited for even after a cancellation, as in shutdown and disk writes, its owner keeps it and awaits it. No unowned tasks.
- Frozen, keyword-only `msgspec.Struct` types for internal data; `msgspec.Raw` for official entries, which keeps their exact bytes.
- msgspec drops unknown fields and accepts duplicate keys silently **[V]**. Official data must therefore never be re-encoded from a typed struct. `SRC-7` needs its own check on official documents, which are about 1 MB. msgspec also does not detect invalid UTF-8 inside skipped or raw values **[V]**, so decode the bytes strictly first.
- `sentinel()` where "absent" differs from `None`. `lazy` imports for type-only names, as Ruff's `TC` rules require on 3.15 **[V]**, and for command-line paths the server does not need.
- `frozendict` is avoided for now, because basedpyright 1.40 rejects its constructor.
- Time and randomness are passed in, never read inside the build.
- No abstract base classes, registries or dependency injection until a second implementation exists. Section differences live in one data table.

### 15.3 Structure and layout

The code follows the **single responsibility principle** (SRP) and **separation of concerns**: a reader can find the one place where something is decided, and change it without touching unrelated code. There are no god files, meaning modules that collect unrelated work because they were convenient.

```text
gossnab/
  pyproject.toml  uv.lock  .python-version  LICENSE  README.md
  AGENTS.md  CLAUDE.md  (imports AGENTS.md)
  .pre-commit-config.yaml
  .github/            dependabot.yml, workflows/ (15.6)
  assets/             gossnab-logo.svg
  docs/               specification.md
  src/gossnab/
    __main__.py       entry point of `python -m gossnab`
    catalog/          the official documents, their sections and CPA's rules
      sections.py       the section table: modes, providers, ID patterns (7.1, 7.2)
      general.py        validation of the general catalog (3.2)
      client.py         the client catalog and its validation (CLI-2)
      holds.py          section holds (6.2)
      strict_json.py    strict decoding (SRC-7)
    config/           configuration
      settings.py       settings types and defaults
      load.py           file, environment, precedence, errors
      urls.py           checks of configured URLs (CFG-5)
      keys.py           what can be a management key (CFG-4)
    sources/          turning downloaded bytes into checked records
      table.py          the source table (6.1)
      official.py  models_dev.py  ultra_page.py  codex_version.py
    additions/        which models are added, and their entries
      selection.py      the additions of all sections (7.6)
      admission.py      admission rules (7.2)
      manual.py         manual models (7.3)
      entries.py        donors and field mapping (7.4)
      reasoning.py      reasoning settings (7.5)
    codex/            Codex rules
      plans.py          plans and tiers (8.2)
      accounts.py       which accounts are asked (8.3)
      version.py        the client version (8.6)
      evidence.py       from answers to evidence (8.3, 8.4)
      templates.py      filtering, agreement, identifiers (8.5)
      entries.py        general entries from templates (8.5)
      selection.py      what a build adds from evidence (8.4, 8.5)
      json_types.py     types of undecoded JSON values
    assembly/         the pure build
      build.py          one build and its fallbacks
      merge.py          order and merging (7.6)
      report.py         the report behind /status
    net/              outgoing HTTP
      fetch.py          bounded requests: conditional downloads and calls to CPA
      retry.py          backoff, Retry-After, jitter
    cpa/              CPA's management API
      client.py         groups of calls, one at a time (KEY-5, Appendix A)
      key.py            key file and lockout protection (9.1)
      accounts.py       collecting Codex answers (8.3)
      reload.py         one reload and its result (NTF-3, NTF-5)
    storage/          files on disk
      atomic.py         safe writes (STO-3)
      snapshots.py      formats, versions, loading
      lock.py           one process per directory (STO-8)
    service/          the running process
      lifecycle.py      startup and shutdown (5.2)
      clock.py          time and randomness, replaceable in tests
      supervisor.py     keeping a task running (ARC-4)
      sources.py        the pollers of all sources, and the input of a build
      polling.py        source polling
      saving.py         writing files in the background
      codex.py          when accounts are asked, and their evidence
      builder.py        when to build
      notifier.py       when to reload
      publication.py    the current publication
      problems.py       the problem codes of 10.1
      logs.py           log format and level
    web/              incoming HTTP
      app.py  catalogs.py  health.py  status.py
    cli/              commands
      main.py  serve.py  check.py
  tests/
    test_architecture.py   the rules below
    unit/             same folders as src/gossnab
    properties/       invariants (16.2)
    service/          scenarios against fake servers
    support/          fake upstreams, fake CPA, synthetic catalogs
  tools/              typing_gate.py
  scripts/            smoke.py, contract.py, agreement.py
```

The packages are fixed. The modules inside them are the intended starting point: a module is created when its feature is, and may be split or renamed as long as the rules hold.

The section table is in `catalog` because startup validation (`CFG-2`, `MAN-2`, `MAN-6`), the Ultra page (`ULT-1`) and admission all need it, and each fact should be stated once. The package of the pure build is called `assembly` because git, pytest and the typing gate all skip a folder named `build` without saying so **[V]**.

- **STR-1** Each module begins with a docstring that states its responsibility in one sentence. If that needs an "and" between unrelated things, the module is split.
- **STR-2** Names say what a module is about. `utils`, `helpers`, `common`, `misc`, `core`, `base`, `shared` and `lib` are not allowed, because they attract unrelated code. A helper lives beside its only user; one with several users gets a module named after what it does.
- **STR-3** A module should stay below about 300 lines and MUST NOT exceed 500. Reaching 300 is a prompt to look for a second responsibility. Files are split by responsibility, never just by length, and tiny files that are always changed together are merged.
- **STR-4** Imports go in one direction. A package may import itself and packages in earlier rows, so there are no import cycles between packages:

  | Row | Packages | I/O |
  |---|---|---|
  | 1 | `catalog` | none |
  | 2 | `config` | reads the file and environment, in `load.py` only |
  | 3 | `sources` | none |
  | 4 | `additions`, `codex` (independent of each other) | none |
  | 5 | `assembly` | none |
  | 6 | `net` | outgoing HTTP |
  | 7 | `cpa`, `storage` | outgoing HTTP, disk |
  | 8 | `service` | runs everything above |
  | 9 | `web` | incoming HTTP |
  | 10 | `cli` | starts the process |

  Packages without I/O may import only `config.settings` from `config`.
- **STR-5** Code lives in packages, one level deep. A package stands for one area of this specification. A new package needs a row in STR-4.
- **STR-6** `__init__.py` contains only its docstring. Names are imported from the module that defines them.
- **STR-7** Each framework stays in one package: Litestar in `web`, Granian in `cli`, aiohttp in `net`. Replacing one then touches one folder.
- **STR-8** Decisions are separate from effects: pure functions decide, and `net`, `cpa`, `storage` and `service` act. A function either computes a result or performs I/O where practical, so rules are tested without mocks.

`tests/test_architecture.py` enforces STR-2 to STR-7, the 500-line limit and the presence of the STR-1 docstring. It judges I/O by imports, so calls that need no banned import, such as `open()`, `datetime.now()`, or `Path.home()` in `config/settings.py`, are caught in review, as is a module with more than one responsibility. `AGENTS.md` repeats these rules in short form, so that every agent working on the project follows them.

This does not call for more abstraction. 15.2 still applies: no interfaces, registries or layers without a present need.

### 15.4 Project setup and packaging

`uv` manages everything: Python, the environment, dependencies, the lock file, builds and the version. There is no `requirements.txt`, `setup.py`, or direct use of `pip` or `venv`.

The repository already has `LICENSE` and `.gitignore`. These commands, run in its root on a branch, create the project **[V, run on a clone of the repository]**:

```sh
uv init --build-backend uv --name gossnab --python 3.15 \
  --description "Serves CLIProxyAPI's model catalogs with newly released models added"
# Edit pyproject.toml as below, and copy .pre-commit-config.yaml and tools/ (15.6), then:
uv add 'litestar>=2.25,<3' 'granian>=2.8,<3' 'aiohttp>=3.14,<4' 'msgspec>=0.23,<0.24'
uv add --dev pytest hypothesis ruff prek
uv run prek install        # without the config it silently skips the commit-msg hook
```

`uv init` creates `pyproject.toml`, `.python-version`, `README.md` and `src/gossnab/__init__.py`, and leaves existing files alone. These edits to `pyproject.toml` are needed:

```toml
[project]                                     # change or add these keys
license = "AGPL-3.0-or-later"
license-files = ["LICENSE"]
requires-python = ">=3.15,<3.16"

[project.scripts]
gossnab = "gossnab.cli.main:main"

[tool.ruff]
line-length = 100
src = ["src", "tests", "tools", "scripts"]

[tool.ruff.lint]
select = ["E", "W", "F", "I", "B", "UP", "SIM", "TC", "ASYNC", "RUF"]
ignore = ["E501"]

[tool.basedpyright]                           # exactly these keys; the typing gate checks it
pythonVersion = "3.15"
typeCheckingMode = "recommended"
include = ["src", "tests", "tools", "scripts"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = ["--import-mode=importlib"]
```

- **PKG-1** `license` and `license-files` MUST be set. Without them the built wheel contains no licence text **[V]**, which AGPL distribution requires. Source files carry an SPDX line.
- **PKG-2** `uv.lock` is committed. CI uses `uv sync --locked`, which fails when the lock is out of date instead of changing it. The image uses `--frozen`, like its siblings; CI has already checked that commit's lock.
- **PKG-3** basedpyright is not a dependency. It runs as `uvx basedpyright@latest`, as in the owner's other tooling.
- **PKG-4** Dependencies are not pinned back or delayed, following `edbfi-ci`: a broken release keeps its update PR red. An unavoidable exception is explained at the pin.
- **PKG-5** The `uv_build` range in `[build-system]` allows one minor version. Dependabot raises it **[V]**.

**Daily commands**

| Task | Command |
|---|---|
| Install or update the environment | `uv sync` |
| Run | `uv run gossnab serve` |
| Test | `uv run pytest` |
| Every check that CI's `checks` job runs | `uv run prek run --all-files --hook-stage manual` |
| Set the version | `uv version --bump minor` |
| Build the wheel | `uv build` |

**Docker:** the image has its own repository (15.8). This one contains no Dockerfile.

**Without Docker:** `uv tool install --python 3.15 git+https://github.com/edbfi/gossnab@X.Y.Z`. Gossnab is not published on PyPI (D-9).

### 15.5 Resource targets

Idle memory under 130 MB and peak under 180 MB on arm64; start to first served catalog under 3 seconds with snapshots. The figures cover the whole container, including Granian's supervisor. Measured on 2026-12-22 with the published `nightly` image on a Radxa Dragon Q6A (arm64), without the Codex module, as the median of five restarts **[V]**:

| | Target | Measured |
|---|---|---|
| Restart to first served catalog, with snapshots | 3 s | 2.0 s, of which 1.8 s in the container |
| Idle memory | 130 MB | 89 MB |
| Peak memory | 180 MB | 90 MB |

Without bytecode for the standard library (`IMG-7`), the same restart took 4.0 s.

With the Codex module and one account, only x86-64 has been measured: 94 MB idle and 101 MB at most **[V]**. The module does not delay the first catalog, because accounts are asked after the stored one is served.

### 15.6 Continuous integration

Gossnab follows [`edbfi-ci`](https://github.com/edbfi/edbfi-ci), the owner's shared CI. Its templates are copied, not referenced, and its rules win over this section when they change.

| File | Source | Changes for Gossnab |
|---|---|---|
| `ci.yml` | `ci-python.yml` | Weekly at `8 4 * * 0`; `smoke` on both architectures |
| `pr-policy.yml`, `dependabot-auto-merge.yml`, `immortality.yml`, `pullfrog.yml` | same names | None |
| `dependabot.yml` | `dependabot.python.yml` | None |
| `.pre-commit-config.yaml` | `pre-commit/python/` | Ruff runs from the lock; adds `ruff format --check` and the typing gate |
| `tools/typing_gate.py` | `bazarr-scribe-adapter` | Adds the SPDX line |
| `live.yml` | new | See `CI-5` |

**Jobs in `ci.yml`**

| Job | Runs on | Content | Required |
|---|---|---|---|
| `checks` | amd64 | All hooks: file hygiene, actionlint, zizmor, `privileged-jobs`, lock check, Ruff, typing gate, basedpyright, pytest | through `ci-ok` |
| `smoke` | amd64, arm64 | Tests on arm64; `uv build`; `scripts/smoke.py` installs the wheel with the locked dependencies in a clean environment, starts it, checks `/health` and stops it | through `ci-ok` |
| `ci-ok` | amd64 | Fails unless every job above succeeded | **yes** |
| `audit` | amd64 | `pip-audit` of the locked dependencies; weekly and on `main`, not on PRs | no |

- **CI-1** `ci-ok` and `pr-policy` are the only required checks. A job added for PRs MUST be added to the `needs` of `ci-ok`. Workflows MUST NOT use `paths:` filters, because a skipped workflow leaves a required check pending.
- **CI-2** Every workflow starts with `permissions: {}` and grants each job only what it needs. Actions are pinned to a commit SHA with the version in a comment. Checkouts use `persist-credentials: false`.
- **CI-3** A job that holds a secret other than `GITHUB_TOKEN`, or has write access and is reachable from a PR, follows the rules in `privileged_jobs.py`: no actions, containers or services, and no PR code. PR jobs in Gossnab have read access only.
- **CI-4** The result of a required job MUST NOT depend on models.dev, the official catalogs, CPA or any provider, so an outage elsewhere cannot block a merge. Tests use fake servers. `scripts/smoke.py` starts the real service, so it accepts either a 200 or a 503 with `starting` from `/health`.
- **CI-5** `live.yml` arrives in M2 together with its two scripts. It runs weekly (`51 5 * * 0`) and on demand, is never required, and needs no secrets. `contract.py` starts CPA's published image, `eceasy/cli-proxy-api`, with throwaway keys and reads its model list through Gossnab. `agreement.py` writes its differences to the job summary and fails only when the results stated as **[V]** in 7.1 for `claude` no longer hold.
- **CI-6** Tests that need a real account (Q-1 to Q-3, Q-5 to Q-7) run by hand on the owner's machine. Provider credentials and CPA keys MUST NOT become repository secrets.
- **CI-7** Commits and PR titles follow Conventional Commits, and every commit has a DCO sign-off (`git commit -s`). `pr-policy` checks the PR title and the sign-offs; the local `commit-msg` hook checks commit messages.

**Releases**

1. A PR titled `chore(release): X.Y.Z` changes the version with `uv version X.Y.Z`. Merge it, and wait until `ci-ok` has passed on that commit on `main`.
2. Run `live.yml` by hand while that commit is still the newest on `main`, so that it tests what is released. Check that the run's head SHA is that commit. `contract` must pass; look at the differences `agreement` reports.
3. Check that the tag does not exist yet: `git ls-remote --tags origin X.Y.Z` prints nothing. An existing tag would win over `--target`, and an immutable release would lock it.
4. `gh release create X.Y.Z --title vX.Y.Z --target <merge commit> --generate-notes`. The release notes are the changelog; there is no `CHANGELOG.md`.

- **REL-1** The tag is a plain `X.Y.Z` without `v`, equal to the version in `pyproject.toml`. The Docker repository ignores any other form **[V]**.
- **REL-2** This repository has no release workflow. `gossnab-docker` finds the new release and builds it (15.8). GitHub skips many of its hourly checks, so run `call-update` by hand to publish at once. Publishing a release is therefore what ships it. A published tag is never moved; a mistake is fixed with a new version.

### 15.7 GitHub setup

This comes first (M0), because later PRs depend on it. It follows `edbfi-ci/SETUP.md`. The order matters: auto-merge without a ruleset merges at once.

State on 2026-12-22 **[V]**: everything below is done, except the owner's checks in steps 4 and 6.

| Step | Who | Action |
|---|---|---|
| 1 | Done | First PR (#2): project skeleton with `/health` and a minimal `/status`, this document, and all files of 15.6 **except** `dependabot-auto-merge.yml` and `live.yml` |
| 2 | Done | Apply the settings and the ruleset below, except Dependabot alerts and security updates |
| 3 | Done | `gossnab` was added to the two access tokens and the secrets below were stored on 2026-12-22 |
| 4 | Done, except for one check by the **owner** | Pullfrog is active, `pullfrog.yml` was merged in PR #1, and the review prompt and the settings that its command line offers follow `edbfi-ci`. Still to do in its console: turn off `oss`, and compare the bot PR and base branch switches with `pullfrog-settings.json` |
| 5 | Done | Second PR (#3): `dependabot-auto-merge.yml` |
| 6 | Done, except for one switch by the **owner** | Turn on Dependabot alerts, then security updates. Grouped security updates can only be set in the web interface |
| 7 | Done | Check the result: `immortality.yml` ran by hand, and the first Dependabot PR (#4) merged without help |

**Secrets**

| Name | Store | Token and access | Used by |
|---|---|---|---|
| `DEPENDENCY_AUTOMERGE_TOKEN` | **Dependabot**, never Actions | `edbfi-dependabot-auto-merge`: Contents, Pull requests and Workflows, read and write | `dependabot-auto-merge.yml` |
| `IMMORTALITY_TOKEN` | Actions | `edbfi-workflow-immortality`: Actions read and write, Metadata read | `immortality.yml` |

Both are existing fine-grained tokens with `gossnab` in their repository list. GitHub accepted both as valid when they were stored. The first `immortality.yml` run and the first Dependabot PR proved their permissions. GitHub never shows a token or secret again. If the owner did not keep a value, the token must be regenerated, and the secret then replaced in **every** repository that uses it. To replace one, the owner enters the value in a prompt, never in a chat or on a command line:

```sh
gh secret set DEPENDENCY_AUTOMERGE_TOKEN --app dependabot --repo edbfi/gossnab
gh secret set IMMORTALITY_TOKEN --app actions --repo edbfi/gossnab
```

Nothing else is needed here; the Docker repository has its own secrets (15.8). Pullfrog keeps its subscription in its own account; `BIOME_MIGRATE_TOKEN` and `BUN_MAINTENANCE_TOKEN` are for other stacks; and `VT_API_KEY` is for repositories that attach files to releases.

**Settings**

- Actions: SHA pinning required, default token read-only, and Actions may not create or approve PRs.
- Merging: squash only, with title `PR_TITLE` and message `COMMIT_MESSAGES`; auto-merge on; delete branches after merge; web commit sign-off required.
- Releases: immutable, so a published tag cannot move.
- Security: dependency graph, Dependabot alerts, security updates, secret scanning and push protection.

**Ruleset.** One active ruleset, `main`, on the default branch. Its only rule requires `ci-ok` and `pr-policy` from GitHub Actions (integration 15368), not strict. Its only bypass actor is the repository admin role, mode `always`. This matches `bazarr-scribe-adapter` **[V]**.

### 15.8 Docker repository

The image is built in a separate repository, `edbfi/gossnab-docker`, like the owner's other images. It follows the Hotio structure and uses the shared workflows in `edbfi/base-image`. The template is `bazarr-scribe-adapter-docker`, which also packages a Litestar and Granian application by the owner. The `nightly` branch has exactly the template's layout. CI builds and tests the image on both architectures. The published amd64 image is then pulled and checked by hand: it starts, answers and stops cleanly **[V]**. A one-off run on GitHub's ARM machines showed the same for arm64 **[V]**. Nothing is built locally for this, and arm64 counts as working when its CI build passes (owner's decision).

**Layout**

```text
gossnab-docker/
  .github/workflows/  call-build.yml  call-update.yml
                      immortality.yml  pullfrog.yml      (release branch only)
  linux-amd64.Dockerfile  linux-arm64.Dockerfile         (identical)
  build.sh  meta.json  packages.txt
  .gitattributes  .gitignore  LICENSE  README.md
  docs/assets/gossnab-docker-logo.svg
  root/etc/s6-overlay/
    s6-rc.d/init-setup-app/      port, data directory and ownership
    s6-rc.d/service-gossnab/     starts Gossnab
    user-bundles.d/user/contents.d/
```

**Branches and tags**

| Branch | Builds | Tags of `ghcr.io/edbfi/gossnab-docker` |
|---|---|---|
| `nightly` | Newest commit on Gossnab's `main` | `nightly`, `nightly-<commit>`, `nightly-<version>` |
| `release` (default) | Newest published Gossnab release | `release`, `release-<version>`, `latest` and others |
| `workflows` | Nothing. PRs come from here, because it is the only branch whose pushes `call-build` does not publish. Never run `call-build` on it by hand | – |

`call-update.yml` is scheduled hourly, although GitHub skips many of those runs **[V]**; it can also be started by hand. It writes a new Gossnab version or base image to `meta.json`; that commit starts `call-build.yml`, which builds amd64 and arm64, smoke-tests both and publishes. A new base image also rebuilds an existing version, so version tags can point to a newer build.

- **IMG-1** Changes against the template are limited to names, the port, the environment, the start command, the README and the logo. Like the template, the Dockerfiles have no `COPY LICENSE`. `call-build.yml`, `call-update.yml` and `build.sh` stay byte-identical to it.
- **IMG-2** The service starts with `/app/.venv/bin/python -I -m gossnab serve`. The `gossnab` script MUST NOT be used: its first line points to the build stage's path, and it fails to start **[V]**.
- **IMG-3** The image sets `GOSSNAB_HOST=0.0.0.0` and `GOSSNAB_DATA_DIR=/config/data`. The port comes from Hotio's `PORT` variable, default 8318, which the start script passes on as `GOSSNAB_PORT`. `PUID`, `PGID`, `UMASK` and `TZ` work as in every Hotio image. The key file must be readable by `PUID`.
- **IMG-4** The smoke test requests `/status`, which always answers 200. `/health` answers 503 until the first catalog has arrived, so an outage at GitHub would block a build.
- **IMG-5** The Compose example in the README checks `/health` with `curl`, publishes the port on loopback only, and sets `stop_grace_period: 20s`. On a shared Docker network CPA uses `http://gossnab:8318`.
- **IMG-6** All dependencies have Python 3.15 wheels for Alpine on both architectures **[V]**. The build stage has no compiler, so a missing wheel fails the build.
- **IMG-7** The image MUST contain bytecode for Python's standard library, not only for the packages. The app may not write it, so Python would compile those modules again at every start (15.5).

Compared with an image built here, the Hotio structure means that the container starts as root and then switches to `PUID`, uses a writable root file system, and has no provenance attestation. The owner accepts this for consistency with the other images.

**When.** Only `nightly` publishes at first, so the owner can run every milestone on their own server. `release` starts publishing with the first Gossnab release (M5).

**Setup**

| Step | Who | Action |
|---|---|---|
| 1 | Done | The owner approved the draft |
| 2 | Done | `edbfi/gossnab-docker` was created on 2026-12-22 with default branch `release` and the settings below. `release` holds only the licence, README, logo, `.git*` files, `immortality.yml` and `pullfrog.yml` |
| 3 | Done, except for one switch | Both access tokens include `gossnab-docker`, and the three secrets below are stored. Pullfrog is active; the **owner** still has to turn off `oss` in its console |
| 4 | Done | The Pullfrog settings and review prompt of `edbfi-ci` are applied |
| 5 | Done | Push the draft as `nightly`, with a real commit in `meta.json` and with the full URL because `pushurl` is blocked (step 8). Then add `call-update.yml` to `release`, but **not** `call-build.yml`: there is no release to build. GitHub runs schedules only from the default branch |
| 6 | Not needed | The GHCR package was public from the start **[V]** |
| 7 | Done | Run `call-update` by hand and check its `nightly` job. Until step 9, its `release` job changes nothing, because that branch has no `meta.json` and no image. `immortality` ran successfully too |
| 8 | Done | `gossnab-docker` is in the Hotio family in `edbfi-ci`'s `AGENTS.md`. Set `remote.origin.pushurl` to `no-push-allowed` in every clone, as that file requires |
| 9 | Agent, at M5 | After the first Gossnab release, add `call-build.yml` and the image files to `release` through a PR from `workflows`, with the release `version__command`, `"latest": true`, the description `Releases` and `:release` in the README's Compose example. Run `./build.sh update` before opening it, and check that `version` in `meta.json` equals the published tag: the merge builds that version at once |

**Secrets,** all in the Actions store:

| Name | Value | Used for |
|---|---|---|
| `PERSONAL_TOKEN` | Token `edbfi-hotio-container-sync` | Committing `meta.json`, so that the push starts a build, and updating the website |
| `IMMORTALITY_TOKEN` | Token `edbfi-workflow-immortality` | Keeping the hourly schedule alive |
| `DISCORD_WEBHOOK` | The webhook URL used by the other images | Build notifications |

**Settings,** as in the template repository **[V]**: Actions enabled with a default token that can write, SHA pinning not required, no ruleset, branches deleted after merge, wiki and projects off, topic `docker-image`.

---

## 16. Testing

### 16.1 Gates

`ruff check`, `ruff format --check`, the typing gate, basedpyright in `recommended` mode with no errors or warnings, and `pytest`. One command runs them all, locally and in CI (15.4). Tests run on amd64 and arm64.

Async tests use `asyncio.run` in a small helper, so no pytest plugin is needed.

### 16.2 What to test

| Level | Content |
|---|---|
| Structure | The rules of 15.3, in `tests/test_architecture.py` |
| Rules | One table-driven test per rule in sections 6 to 9, named after its ID |
| Properties (Hypothesis) | The invariants below, over generated catalogs |
| Service | Fake upstreams and a fake CPA on local ports with a controllable clock: polling, holds, restarts, lockout protection, reload retries |
| HTTP | GET and HEAD, headers, 503 before readiness |
| Contract | A real CPA container configured to read from Gossnab; check that additions appear in its model list. Runs weekly, on demand and before releases (`CI-5`) |
| Live agreement | Weekly and non-blocking: rebuild recent **official** entries from models.dev and report differences. Detects drift in the mapping (`CI-5`) |

**Invariants**

1. Removing the additions from the output gives exactly the accepted official data.
2. No section contains a duplicate ID.
3. An official ID is never also an addition.
4. The output always passes the CPA validation rules.
5. Input order of candidates and hash seeds do not affect the output bytes.
6. Adding a malformed record to a metadata source never changes any other addition.
7. A Codex addition from evidence is confirmed by every complete account in its tier, and its template is in the client catalog.

Avoid tests that repeat the implementation, check log wording, or test the libraries.

### 16.3 Acceptance examples

Synthetic data, with `released_after` at its default.

| # | Given | Expect |
|---|---|---|
| 1 | models.dev lists new `claude-example-6` with efforts low to max | Added to `claude` with those levels, `dynamic_allowed: true`, `zero_allowed: false` |
| 2 | Next official update includes it with different limits | Only the official entry is served; one reload is sent |
| 3 | A Gemini model is official in `aistudio` with 65,536 output tokens; models.dev says 32,768 | Addition to `gemini` uses 65,536 |
| 4 | A new model outputs text and audio | Rejected: `modality` |
| 5 | `claude-example-6` is new and `claude-example-6-20261201` is official | Rejected: `alias` |
| 6 | Official `claude` contains a duplicate while `gemini` gains a model | Old `claude`, new `gemini` |
| 7 | Upstream serves A, then B with an invalid `claude`, then A again | `claude` leaves the hold on the next poll, although A's ETag was seen before |
| 8 | Two Plus accounts; only one lists `gpt-example` | Not added |
| 9 | Both list it; later one times out for two days | Stays; removed 24 hours after the last complete pass |
| 10 | Example 9, with a Gossnab restart during the outage | Same result |
| 11 | Wrong management key, Codex active | Exactly one management request until the key changes |
| 12 | Codex evidence exists and the key becomes invalid | The addition disappears 24 hours after the last complete pass, without any further poll |
| 13 | First start; upstream returns `{"gemini": []}` | 503, and nothing is stored |
| 14 | An account lists a slug that has an official template but is missing from its tier | Not added |
| 15 | One manual `from` model is missing from its provider | Only that model is skipped |
| 16 | An official section has been empty for over 24 hours and is accepted; Gossnab restarts | The snapshot loads and is served |
| 17 | A section is held; upstream is unreachable when the 24 hours end | The hold continues until a fetch succeeds |
| 18 | A Codex addition's general entry becomes official; its template does not | The official entry and Gossnab's template are both served |
| 19 | The official template for a Codex addition arrives between passes | Official template only, no duplicate slug, no generated entries left |
| 20 | An account's template has no `tool_mode`, or an empty `model_messages` | Withheld from both catalogs |
| 21 | `gemini-example-5` is new in models.dev; it is on Google's Ultra page | Added to `gemini`, `aistudio` and `google-ultra` |
| 22 | The same, but it is not on the page | Added to `gemini` and `aistudio`; rejected for `google-ultra`: `not_confirmed` |
| 23 | Management access configured, no `[codex]` section | The Codex module is active and says so at startup |
| 24 | `gossnab serve --config <file>` with its own `source_url` | The worker uses that file (`ARC-7`): its `source_url` appears in the `Link` header |
| 25 | An ordinary user runs `gossnab serve` with no configuration | It starts and stores snapshots in the user's state directory (`CFG-8`) |

---

## 17. Milestones

| | Scope | Done when |
|---|---|---|
| **M0** | Project skeleton (15.4), CI (15.6), GitHub setup (15.7), empty service with `/health`, `Link` header, configuration loading and a minimal `/status`; `AGENTS.md` and the structure test (15.3); Docker repository with its `nightly` channel (15.8) | All steps of 15.7 and steps 1 to 8 of 15.8 are done; `ci-ok` is green; the nightly image passes CI on amd64 **and arm64**, and the published amd64 image starts, answers and stops cleanly; example 24 passes |
| **M1** | Official catalogs: fetching, holds, storage, serving | CPA runs from Gossnab with no difference from the official catalogs |
| **M2** | Automatic additions, manual models, `/status`, `gossnab check`, `live.yml` | Examples 1 to 7, 13, 15 to 17, 21, 22 and 25 pass, without the reload in example 2; live results match the table in 1.1, allowing for upstream changes; Antigravity checked with a real account |
| **M3** | CPA reloads and key protection | Example 11 and the reload in example 2 pass; reload confirmed against a real CPA |
| **M4** | Codex module | Examples 8 to 10, 12, 14, 18 to 20 and 23 pass; checked with a real account, with the owner's consent |
| **M5** | Documentation, measurements on ARM, first release, `release` channel of the image (15.8, step 9) | Contract test passes; a week of continuous running without intervention; `gossnab-docker:latest` runs the released version |

M1 to M3 are already useful. The first release needs all milestones.

Each milestone is one or more small PRs. A PR names the requirement IDs it implements, and a change in behaviour updates this document in the same PR.

---

## 18. Decisions and open questions

### 18.1 Recommended decisions

| ID | Decision | Alternative |
|---|---|---|
| **D-1** | `AGPL-3.0-or-later`. **Decided by the owner** | `AGPL-3.0-only`, if future licence versions should not apply automatically |
| **D-2** | Codex module on by default, with an off switch. **Decided by the owner** | Off by default, or left out |
| **D-3** | Treat a model removed from an official section like any other missing model (7.2) | Never re-add observed removals: closer to the maintainers' choices, but hides models such as `gemini-4-carbon` |
| **D-4** | Allow Gemini previews | Stable models only |
| **D-5** | Litestar and Granian | Starlette and uvicorn: 24 MB idle in testing |
| **D-6** | Kimi, xAI and Meta pass through only. Kimi and xAI **decided by the owner**, who has no accounts to test them; Meta follows for the same reason | Add them once there are reliable output limits and a way to test |
| **D-7** | Google AI Ultra additions are automatic, confirmed by Google's page. Support was **requested by the owner** | Manual only |
| **D-8** | The image is built in a separate `gossnab-docker` repository with the Hotio structure (15.8). **Decided by the owner** | Build it in this repository: one repository, a locked-down container and attestations, but unlike the owner's other images |
| **D-9** | No PyPI package. Proposed | Publish with trusted publishing, which needs no secret. The name `gossnab` was free on 2026-12-22 **[V]** |
| **D-10** | CI follows `edbfi-ci`. **Decided by the owner** | – |

### 18.2 Open questions

| ID | Question | Plan |
|---|---|---|
| **Q-1** | Do generated Copilot additions appear for an account that has the model? The source says yes | Confirm in M2; needs a Copilot account |
| **Q-2** | Does the Gemini API accept all generated reasoning levels for Helium? | One request per level in M2; needs an API key |
| **Q-3** | Does the Codex service require the client headers, and does it hide models by version? | **Answered** with a real account on 2026-12-22: the headers make no difference, and `client_version=0.100.0` got 1 model instead of 13 |
| **Q-4** | Can Gossnab legally redistribute the merged official data on a public server? | Not needed for private use. Ask the maintainers to add a licence before recommending public hosting |
| **Q-5** | Do Codex templates legitimately differ between plans? If so, `CDX-12` is too strict | Open: needs accounts on two plans. Nine real templates of one account passed every rule when treated as new |
| **Q-6** | Does CPA list a new Antigravity model for a real account while it reads from Gossnab? The source says yes | **Answered** with a real account on 2026-12-22: yes. CPA kept all its models after the switch, including those it had discovered live |
| **Q-7** | Does CPA's Ultra path accept `gemini-helium` with each level? | One request per level in M2, only if the owner uses Ultra with CPA |

### 18.3 Later, if needed

- An optional Anthropic API key. Its Models API reports limits, effort levels, thinking types and web search per model **[V]**, which would replace the guesses in 7.5.
- An optional Gemini API key to confirm that new model IDs are callable.
- A command that prints a ready-made entry, to contribute missing models to the official catalogs.

---

## 19. References

- CLIProxyAPI: <https://github.com/router-for-me/CLIProxyAPI>
- Official catalogs: <https://github.com/router-for-me/models>
- models.dev: <https://models.dev>
- Gemini API models: <https://ai.google.dev/gemini-api/docs/models>
- Google AI Ultra pilot: <https://aistudio.google.com/docs/google-ai-plan-in-other-apps>
- Antigravity CLI issue on Helium in API key mode: <https://github.com/google-antigravity/antigravity-cli/issues/2708>
- Gemini Helium migration guide: <https://docs.cloud.google.com/gemini/platform/models/guides/gemini-helium>
- Claude Models API: <https://platform.claude.com/docs/en/api/models/list>
- Shared CI: <https://github.com/edbfi/edbfi-ci>
- Template for the image: <https://github.com/edbfi/bazarr-scribe-adapter-docker>
- uv: <https://docs.astral.sh/uv/>
- Litestar: <https://litestar.dev> · Granian: <https://github.com/emmett-framework/granian>

---

## Appendix A. CPA management wire formats

All **[V]** in source. Only the fields Gossnab uses are shown; others are ignored. Every request sends `Authorization: Bearer <management key>`.

**List credentials:** `GET {cpa}/v8/management/credentials`, without paging parameters, which returns all entries.

```json
{
  "files": [
    {
      "id": "used only for CDX-16",
      "name": "used only for CDX-16",
      "auth_index": "a1b2",
      "provider": "codex",
      "disabled": false,
      "status": "active",
      "account_type": "oauth",
      "requires_sign_in": false,
      "use_siwc": false,
      "email": "used only for CDX-16",
      "id_token": { "plan_type": "plus", "chatgpt_account_id": "…" }
    }
  ]
}
```

`id_token` and its members can be absent. `use_siwc` marks a separate sign-in type whose token the relay cannot supply.

**Proxied request:** `POST {cpa}/v8/management/requests/api-call`

```json
{
  "auth_index": "a1b2",
  "method": "GET",
  "url": "https://chatgpt.com/backend-api/codex/models?client_version=0.179.0",
  "header": {
    "Accept": "application/json",
    "Authorization": "Bearer $TOKEN$",
    "Chatgpt-Account-Id": "…"
  }
}
```

The answer is 200 whenever the provider replied, whatever it replied. `body` is a string containing JSON.

```json
{ "status_code": 200, "header": { "Content-Type": ["application/json"] }, "body": "{\"models\": []}" }
```

A 400 means that CPA has no usable token for the account, and a 502 that the provider was unreachable. Both make the account incomplete.

**Reload:** `POST {cpa}/v8/management/models/refresh`, no body. The answer has the same shape for 200 and 502.

```json
{
  "ok": true,
  "catalogs": {
    "catalog": { "source": "http://gossnab:8318/models.json", "refreshed": true },
    "codex-catalog": { "source": "…", "refreshed": false, "skipped": true, "error": "…" }
  }
}
```
