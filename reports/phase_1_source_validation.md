# Phase 1 — GitLab source validation

## Outcome

The approved smoke test completed. The project-local Python environment works, the public handbook is pinned to a Git commit, and GitLab returned public incident, review, issue, merge request, and documentation records without credentials. Separate anonymous requests for labels, notes, discussions, and issue links were denied.

## Local environment and snapshot

- `.venv` uses standalone CPython **3.14.7** and pip **26.2.1**. The sole added dependency is **PyYAML 6.0.4**, pinned to the Windows x64 wheel hash. `yaml.safe_load` parsed front matter as structured metadata. The API checks used Python's standard library.
- The handbook clone is shallow on `main` at `9ace3bdcc0443d33122a7fe10049c1d4306aceb7` with tree `f1da19c432c5f46342c6c938e2d0678651c1a35d`. The tracked working tree was clean. [Pinned handbook snapshot](https://gitlab.com/gitlab-com/content-sites/handbook/-/tree/9ace3bdcc0443d33122a7fe10049c1d4306aceb7)
- The checkout contains **6,719 tracked files**, including **4,751 Markdown files**. Of those, **4,194** are under `content/handbook/` and **431** are in the job-description library. These are inventory counts for the checkout.
- Tracked files occupy **183,271,900 bytes** and the Git pack directory occupies **138,501,199 bytes**, **306.9 MiB** combined. Free space after the clone and virtual environment was approximately **10.80 GiB**.
- Five sampled front-matter blocks parsed successfully. They covered the handbook home, handbook usage, engineering, incident management, and onboarding. The [handbook manifest](../data/manifests/phase_1_handbook.json) records their paths, parsed keys, SHA-256 hashes, and the tracked license file.

## Public scope and licensing

- **S01–S05.** The handbook, usage page, engineering handbook, and incident policy are documented in the single pinned checkout. Use the canonical handbook URLs for citations and avoid counting the same Markdown through multiple handbook views. GitLab identifies its public handbook as **CC BY-SA 4.0**. The root `LICENSE` contains separate MIT-style software terms and refers to original third-party component licenses. [Handbook usage and license](https://handbook.gitlab.com/handbook/about/handbook-usage/#external-use-of-the-handbook)
- **S06, S12, S13.** Production project ID **7444821**. Five records returned by the incident-type filter were public and explicitly typed `incident`. The unfiltered page consisted of generic `issue` records, some with an `incident` label. Reviews **#20942** and **#21629** were public descriptions typed `issue`, with an `incident-review` label. The type, labels, and review references will all matter for classification.
- **S07–S10.** Product project ID **278964**. Five public product issues and five merged requests were sampled. The product documentation site points to `doc/` in the product repository. Five Markdown documents were verified by decoding the file API response and matching its SHA-256 at the same Git revision. GitLab's documentation licensing statement identifies **CC BY-SA 4.0** for the documentation content. Reuse terms for issue descriptions, merge request discussions, notes, and embedded third-party content still need source-specific review before redistribution. [Documentation architecture](https://docs.gitlab.com/development/documentation/site_architecture/#source-files) · [GitLab documentation license statement](https://docs.gitlab.com/legal/developer_certificate_of_origin/#license)
- **S11.** The status homepage and the advertised RSS feed answered anonymous HEAD requests. No status records were retained. [GitLab status and RSS link](https://status.gitlab.com/)

## Request results

The recorded smoke test sent **27** requests to the GitLab API or public status/work-item endpoints, with **20 HTTP 200**, **5 HTTP 401**, and **2 HTTP 404**. List probes stopped after the first page. Counts refer to records or tree entries returned by that request. HEAD checks report reachability only. API response bodies were inspected in memory.

| Check | Request | HTTP | Returned | Next page advertised | Evidence |
| --- | --- | ---: | ---: | --- | --- |
| gitlab-com/gl-infra/production project | [GET](https://gitlab.com/api/v4/projects/gitlab-com%2Fgl-infra%2Fproduction) | 200 | 1 | — | Project ID 7444821, branch `master`, visibility public. |
| gitlab-org/gitlab project | [GET](https://gitlab.com/api/v4/projects/gitlab-org%2Fgitlab) | 200 | 1 | — | Project ID 278964, branch `master`, visibility public. |
| Production severity labels | [GET](https://gitlab.com/api/v4/projects/7444821/labels?search=severity&per_page=5) | 401 | — | — | Authentication required for this request. Labels embedded in accessible issue records remain available. |
| Production incidents | [GET](https://gitlab.com/api/v4/projects/7444821/issues?scope=all&state=all&per_page=5&issue_type=incident) | 200 | 5 | Yes | IIDs 19934, 19931, 19930, 19929, 19924. Types incident (5). |
| Production mixed work items | [GET](https://gitlab.com/api/v4/projects/7444821/issues?scope=all&state=all&per_page=5) | 200 | 5 | Yes | IIDs 23723, 23721, 23720, 23718, 23717. Types issue (5). |
| Production item #20942 | [GET](https://gitlab.com/api/v4/projects/7444821/issues/20942) | 200 | 1 | — | IIDs 20942. Types issue (1). |
| Production item #21629 | [GET](https://gitlab.com/api/v4/projects/7444821/issues/21629) | 200 | 1 | — | IIDs 21629. Types issue (1). |
| Production item #20939 | [GET](https://gitlab.com/api/v4/projects/7444821/issues/20939) | 404 | — | — | The linked issue was not available through this REST route. |
| Production review #20942 public-comment sample | [GET](https://gitlab.com/api/v4/projects/7444821/issues/20942/notes?activity_filter=only_comments&per_page=5) | 401 | — | — | Authentication required for this request. Parent review description was readable. |
| Production review #20942 issue links | [GET](https://gitlab.com/api/v4/projects/7444821/issues/20942/links?per_page=5) | 401 | — | — | Authentication required for this request. |
| GitLab product issues | [GET](https://gitlab.com/api/v4/projects/278964/issues?scope=all&state=all&per_page=5) | 200 | 5 | Yes | IIDs 646034, 646033, 646032, 646031, 646030. Types issue (5). |
| GitLab product merged merge requests | [GET](https://gitlab.com/api/v4/projects/278964/merge_requests?scope=all&state=merged&per_page=5) | 200 | 5 | Yes | IIDs 279678, 279656, 279644, 279634, 279633. |
| Product MR !279644 public-comment sample | [GET](https://gitlab.com/api/v4/projects/278964/merge_requests/279644/notes?activity_filter=only_comments&per_page=5) | 401 | — | — | 401 Unauthorized |
| Product MR !279644 discussions | [GET](https://gitlab.com/api/v4/projects/278964/merge_requests/279644/discussions?per_page=5) | 401 | — | — | 401 Unauthorized |
| Product MR !279644 closing issues | [GET](https://gitlab.com/api/v4/projects/278964/merge_requests/279644/closes_issues?per_page=5) | 200 | 0 | — | Empty collection in this sample. |
| GitLab product documentation tree | [GET](https://gitlab.com/api/v4/projects/278964/repository/tree?path=doc%2Fuser%2Fproject%2Frepository&ref=master&per_page=10) | 200 | 10 | Yes | Found 1 Markdown file candidate in these tree entries. |
| Product documentation file doc/user/project/repository/_index.md | [GET](https://gitlab.com/api/v4/projects/278964/repository/files/doc%2Fuser%2Fproject%2Frepository%2F_index.md?ref=master) | 200 | 1 | — | 11,755 decoded bytes. |
| Public status summary | [GET](https://status.gitlab.com/api/v2/status.json) | 404 | — | — | The candidate JSON path was unavailable. GitLab publishes an RSS link. |
| Supplementary product documentation tree | [GET](https://gitlab.com/api/v4/projects/278964/repository/tree?path=doc%2Fuser%2Fproject%2Fmerge_requests&ref=dce57dee855e9575ce4ab653513eebe846fe719b&per_page=10) | 200 | 10 | Yes | Found 4 Markdown file candidates in these tree entries. |
| Product documentation file doc/user/project/merge_requests/_index.md | [GET](https://gitlab.com/api/v4/projects/278964/repository/files/doc%2Fuser%2Fproject%2Fmerge_requests%2F_index.md?ref=dce57dee855e9575ce4ab653513eebe846fe719b) | 200 | 1 | — | 22,979 decoded bytes and checksum matched. |
| Product documentation file doc/user/project/merge_requests/allow_collaboration.md | [GET](https://gitlab.com/api/v4/projects/278964/repository/files/doc%2Fuser%2Fproject%2Fmerge_requests%2Fallow_collaboration.md?ref=dce57dee855e9575ce4ab653513eebe846fe719b) | 200 | 1 | — | 3,357 decoded bytes and checksum matched. |
| Product documentation file doc/user/project/merge_requests/authorization_for_merge_requests.md | [GET](https://gitlab.com/api/v4/projects/278964/repository/files/doc%2Fuser%2Fproject%2Fmerge_requests%2Fauthorization_for_merge_requests.md?ref=dce57dee855e9575ce4ab653513eebe846fe719b) | 200 | 1 | — | 3,338 decoded bytes and checksum matched. |
| Product documentation file doc/user/project/merge_requests/auto_merge.md | [GET](https://gitlab.com/api/v4/projects/278964/repository/files/doc%2Fuser%2Fproject%2Fmerge_requests%2Fauto_merge.md?ref=dce57dee855e9575ce4ab653513eebe846fe719b) | 200 | 1 | — | 13,249 decoded bytes and checksum matched. |
| Published GitLab status home | [HEAD](https://status.gitlab.com/) | 200 | — | — | Reachable. No history body requested. |
| Production incident #20939 canonical work-item page | [HEAD](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/20939) | 200 | — | — | HTTP 200 for the page shell. No readable incident body was confirmed in the public view. |
| Pinned repository documentation checksum | [GET](https://gitlab.com/api/v4/projects/278964/repository/files/doc%2Fuser%2Fproject%2Frepository%2F_index.md?ref=dce57dee855e9575ce4ab653513eebe846fe719b) | 200 | 1 | — | 11,755 decoded bytes and checksum matched. |
| GitLab status website's advertised RSS | [HEAD](https://status.gitlab.com/pages/5b36dc6502d06804c08349f7/rss) | 200 | — | — | Reachable. HEAD reported application/rss+xml. No feed records collected. |

Project responses included `id`, `default_branch`, and `visibility`. Issue responses included `iid`, `issue_type`, `state`, `confidential`, `labels`, and `description`. Merge request responses included `iid`, `state`, `merged_at`, and `user_notes_count`. File responses included `file_path`, `size`, `commit_id`, and `content_sha256`. Comment text requires its own response.

## Errors, impact, and recovery checkpoint

- **HTTP 401 Unauthorized.** The production labels catalog, review #20942 notes and issue links, and the sampled product merge request notes and discussions rejected anonymous requests. The verified immediate cause is missing authentication for these requests. The samples establish that selected parent records are public, and the separate resources remain access gaps. Phase 2 can use labels carried by the accessible records. Collection of the denied resources would require a separately authorized read-only access check. [GitLab authentication documentation](https://docs.gitlab.com/api/rest/authentication/)
- **HTTP 404 Not found for #20939.** The verified production project ID and IID were used. Its public work-item URL returned HTTP 200 for the page shell, and a readable underlying incident record could not be confirmed. Whether the item is private, unavailable, or exposed through a different documented interface remains unresolved. Preserve review #20942's citation as a reference to an unresolved target.
- **HTTP 404 Not Found for the candidate status JSON route.** The published status page's own RSS link answered HEAD with HTTP 200 and an RSS content type. That link is a candidate for the optional status scope in a later phase.
- **HTTP 200 with zero linked closing issues** for the sampled merge request is a valid empty response for that request. The relationship count remains limited to the sample.
- One product documentation directory returned 10 tree entries with one Markdown file. A second targeted directory exposed four additional Markdown files. All five decoded file checksums matched when fetched at the pinned product commit.

## Commands and files

Executed from the existing project root:

```powershell
py -3.14 -m venv .venv
& '.venv/Scripts/python.exe' -B -m pip --isolated install --index-url https://pypi.org/simple --disable-pip-version-check --no-cache-dir --only-binary=:all: --require-hashes -r requirements.txt
& '.venv/Scripts/python.exe' -B -m pip --isolated check
git -c credential.helper= -c core.longpaths=true -c core.hooksPath=NUL clone --depth 1 https://gitlab.com/gitlab-com/content-sites/handbook.git data/raw/handbook
git -C data/raw/handbook rev-parse HEAD
git -C data/raw/handbook rev-parse --is-shallow-repository
git -C data/raw/handbook ls-files -z
git --no-optional-locks -C data/raw/handbook status --porcelain --untracked-files=no
git check-ignore -- .venv/Scripts/python.exe data/raw/handbook/LICENSE
& '.venv/Scripts/python.exe' -B 'pipelines/prepare_gitlab_data.py' verify
```

The clone process used `GIT_TERMINAL_PROMPT=0` and `GIT_LFS_SKIP_SMUDGE=1`. One-off Python STDIN commands ran the requests shown in the table, inventoried the tracked checkout, parsed five YAML samples, and verified the product checksums. PowerShell copied and checked the specification, measured disk space, inspected file permissions, and verified the existing SQLite checksum.

| File or folder | Purpose |
| --- | --- |
| `.venv/` and `requirements.txt` | Project Python environment and reproducible front-matter parser dependency. |
| `docs/GITLAB_DATA_ACQUISITION_AND_DATABASE_SETUP.md` | Project copy of the attached specification. Its SHA-256 matched the original. |
| `data/raw/handbook/` and `data/manifests/phase_1_handbook.json` | Raw shallow clone and its commit, checksums, file inventory, and sample evidence. |
| `.gitignore` | Added the project virtual environment to the existing ignore rules. |
| `docs/PROJECT_STRUCTURE.md` and `reports/phase_1_source_validation.md` | Project navigation and the Phase 1 checkpoint. |

The original SQLite baseline passed its integrity, search, and read-only write-rejection checks. Its SHA-256 is `d6759bf9aeaa5f02dec789cba6d0743021f7909f96a8117a575a5bcb94e7c70c`, matching Phase 0. The raw handbook and its license retained the restricted Windows owner, SYSTEM, and administrators access entries.

## Phase 2 approval gate

Recommended scope for separate approval is bounded collection from the verified anonymous GitLab endpoints, with explicit coverage entries for unavailable relationships. A decision on authorized read-only access for denied resources is needed before collecting them. The pinned handbook, validated project IDs, and successful file route are the restart checkpoint.
