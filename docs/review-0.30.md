# Pull request review for 0.20.2 and 0.30

We compared 40 proposed revisions with their merge bases. The review
covered source changes, credentials, subprocesses, file access, external
destinations, dependency changes and test coverage. Each proposal received
a second source review. Several branches include the same earlier commits.
The table explains which parts were suitable for this release.

We found unsafe behavior in several proposals. The review did not establish
deliberate malicious intent. Static checks and tests cannot establish the
absence of hidden behavior in every external binary.

**Merged** means the submitted history is included. **Rebuilt** and
**integrated by adaptation** credit the original idea while keeping only
the reviewed behavior. Changes listed as deferred remain separate work.

| PR | Contributor | Reviewed revision | Decision | Scope and rationale |
| --- | --- | --- | --- | --- |
| [#156](https://github.com/PleasePrompto/ductor/pull/156) | ryuhaneul | `2b46163ee046` | Deferred | The interactive Claude prototype auto-confirms trust prompts. Terminal selection can conflate distinct chat IDs. Keep this draft open until session identity and confirmation prompts have independent controls. |
| [#186](https://github.com/PleasePrompto/ductor/pull/186) | ryuhaneul | `91adad4af6e7` | Merged | The bundled guidance now keeps shell work attached to its result. No installer or permission change. |
| [#192](https://github.com/PleasePrompto/ductor/pull/192) | liuh886 | `72eb020a5b33` | Merged | Watch configuration content across equal timestamps. The integrated loader rejects invalid edits without logging credentials. |
| [#193](https://github.com/PleasePrompto/ductor/pull/193) | liuh886 | `4a62b68d2374` | Merged | Keep operator-provided Codex argument tokens on resume, before the session and stdin delimiter. |
| [#194](https://github.com/PleasePrompto/ductor/pull/194) | ryuhaneul | `8a114b0355df` | Merged and hardened | Grok support uses a pinned native package, with install scripts disabled. Sharing the host login directory requires an explicit setting. |
| [#196](https://github.com/PleasePrompto/ductor/pull/196) | Skezza | `accc76134846` | Partly integrated, deferred | Child processes discard inherited chat and task IDs. Desktop transcript indexing and inferred directories could cross conversation boundaries. Keep history import and billing-sensitive Fast controls open for a narrower design. |
| [#198](https://github.com/PleasePrompto/ductor/pull/198) | tanaer | `547898a5d0f2` | Rebuilt | Private task progress uses elapsed time and counts. Forwarding draft worker text could disclose intermediate tool data. Codex event filtering is handled independently. |
| [#199](https://github.com/PleasePrompto/ductor/pull/199) | AmirHosseinCV | `22beaee26de1` | Merged and hardened | OpenCode uses stdin for prompts, verified sandbox dependencies and optional credential mounts. Malformed output and provider errors must stay out of chat. |
| [#200](https://github.com/PleasePrompto/ductor/pull/200) | ali-rajabpour | `c110ba9a8df9` | Rebuilt | Claude account changes require a private, expiring operator selection and a validated credential store. A mutable list position alone cannot authorize a switch. |
| [#201](https://github.com/PleasePrompto/ductor/pull/201) | mberthelier94 | `d8af103657e9` | Rebuilt | Follow-up context is limited to the destination and expires. Failed or broadcast reports cannot supply the next private prompt. |
| [#202](https://github.com/PleasePrompto/ductor/pull/202) | ali-rajabpour | `ceb8c5f93597` | Rebuilt | An operator can browse and copy skill commands. A click cannot run a skill or send a prompt. |
| [#203](https://github.com/PleasePrompto/ductor/pull/203) | mukhayyar | `f93118b0f33b` | Rebuilt | Oh My Pi is opt-in. The original CLI installation hint and lock changes were discarded. Explicit aliases and verified terminal session IDs prevent ambiguous provider selection and latest-session reuse. |
| [#204](https://github.com/PleasePrompto/ductor/pull/204) | ali-rajabpour | `0a3affcfb97f` | Rebuilt | File operations require dedicated project roots and private operator access. Unrestricted archives of bot homes could include credentials. |
| [#205](https://github.com/PleasePrompto/ductor/pull/205) | ali-rajabpour | `c0eec89020ee` | Rebuilt | The Claude role chooser accepts trusted configured roles only. The first pending message belongs to its operator and conversation. |
| [#206](https://github.com/PleasePrompto/ductor/pull/206) | ali-rajabpour | `1d780eea6ca5` | Rebuilt | Git requires preconfigured HTTPS destinations and a confirmed branch preview. The bot checks the reviewed tips and rejects hook or helper execution. |
| [#207](https://github.com/PleasePrompto/ductor/pull/207) | ali-rajabpour | `710a7098df3e` | Rebuilt | Bounded document uploads need confirmation and cannot replace an existing item. Automatic archive extraction was omitted. |
| [#208](https://github.com/PleasePrompto/ductor/pull/208) | ali-rajabpour | `742f5a98d390` | Rebuilt | A topic binds to an approved project and validates the choice again before execution. Stored paths alone cannot grant access. |
| [#209](https://github.com/PleasePrompto/ductor/pull/209) | ali-rajabpour | `e5f2873db3ce` | Rebuilt | The entire guest group is reserved. Only provisioned topics use separate Linux workers. A prompt alone cannot contain guest access. |
| [#210](https://github.com/PleasePrompto/ductor/pull/210) | ali-rajabpour | `b57eb057692f` | Declined | A scheduled wipe could delete data in unrelated topics. No automatic guest history or project removal is included. |
| [#211](https://github.com/PleasePrompto/ductor/pull/211) | ali-rajabpour | `aad19e58294d` | Rebuilt | Generated tool references remain anchored to the trusted workspace when the CLI starts in another project. |
| [#212](https://github.com/PleasePrompto/ductor/pull/212) | ali-rajabpour | `449f2c8fd63a` | Rebuilt | The launch path keeps workspace references stable without rewriting arbitrary user messages or source code. |
| [#213](https://github.com/PleasePrompto/ductor/pull/213) | ali-rajabpour | `2d7aceb12fb8` | Rebuilt | Rename, create and trash are confined to approved roots. Destructive confirmations expire and recheck the selected item. |
| [#214](https://github.com/PleasePrompto/ductor/pull/214) | ali-rajabpour | `8da4fa77b191` | Integrated by adaptation | The new /files command keeps /showfiles as a compatibility alias. |
| [#215](https://github.com/PleasePrompto/ductor/pull/215) | ali-rajabpour | `d55e44389bfa` | Superseded | The inline menu supersedes the persistent keyboard and avoids treating menu labels as user prompts. |
| [#216](https://github.com/PleasePrompto/ductor/pull/216) | ali-rajabpour | `71bb8cfe4e19` | Rebuilt | The two-column inline menu uses registered actions. Maintenance operations require private authorization at execution time. |
| [#217](https://github.com/PleasePrompto/ductor/pull/217) | ali-rajabpour | `a74f481fb0a7` | Integrated by adaptation | The short Telegram picker and full help share the existing commands. Hidden commands remain usable. |
| [#218](https://github.com/PleasePrompto/ductor/pull/218) | ali-rajabpour | `12b6ffad6dc2` | Rebuilt | Guest topics accept only plain questions. Commands and file actions stay outside the guest worker. |
| [#219](https://github.com/PleasePrompto/ductor/pull/219) | ali-rajabpour | `52fd249b35d9` | Rebuilt | A preconfigured account and peer-checked socket determine worker identity. Changing a directory cannot select host privileges. No runtime sudo switch is used. |
| [#220](https://github.com/PleasePrompto/ductor/pull/220) | ali-rajabpour | `38d676d30d89` | Rebuilt | Home opens the linked project or approved project list. The filesystem root is unavailable. |
| [#221](https://github.com/PleasePrompto/ductor/pull/221) | ali-rajabpour | `79800e8100ca` | Integrated by adaptation | The project picker excludes General and ignores topic-name guesses when explicit topic choices are enabled. |
| [#222](https://github.com/PleasePrompto/ductor/pull/222) | ali-rajabpour | `47c60ed74461` | Rebuilt | Copy and move stay within one project. Confirmation checks the original item and refuses replacement, links and unbounded directory trees. |
| [#223](https://github.com/PleasePrompto/ductor/pull/223) | ali-rajabpour | `fc8f7b5be99e` | Rebuilt | Absolute paths appear only in the private operator management view. Group menus use project labels. |
| [#224](https://github.com/PleasePrompto/ductor/pull/224) | ali-rajabpour | `fd7c600ef4c1` | Integrated by adaptation | Browsing a folder no longer offers an action that sends its path to the agent. |
| [#225](https://github.com/PleasePrompto/ductor/pull/225) | ali-rajabpour | `adda2116f685` | Superseded | A role change is conveyed through trusted Claude instructions. Injecting an extra user message could misattribute the role change. |
| [#226](https://github.com/PleasePrompto/ductor/pull/226) | ali-rajabpour | `6412c906e641` | Rebuilt | The chosen Claude identity is supplied on resumed turns from a trusted catalogue. Role changes use single-use controls. |
| [#227](https://github.com/PleasePrompto/ductor/pull/227) | ali-rajabpour | `7cd4119c29be` | Declined | The proposed handoff writes into repositories before checking ignore rules, can remove existing files and replaces task handling. This release keeps the task hub and avoids repository handoff files. |
| [#229](https://github.com/PleasePrompto/ductor/pull/229) | Sylvan-Cheng | `888b06597070` | Merged | Simplified Chinese translations were reviewed for links and aligned with the current message keys. |
| [#233](https://github.com/PleasePrompto/ductor/pull/233) | borgle | `4bfac4d26e25` | Merged and hardened | Forwarded rich posts render as bounded text without remote fetches. Invalid and deeply nested blocks are handled defensively. |
| [#234](https://github.com/PleasePrompto/ductor/pull/234) | ryuhaneul | `353a058fbeff` | Merged | Heartbeat checks preserve the conversation's selected model. |
| [#236](https://github.com/PleasePrompto/ductor/pull/236) | shamilhabeebnelli | `1aed98046b43` | Merged and hardened | Antigravity no longer searches transcripts for answers. Current-process output and matching conversation IDs determine the response. |

## Dependency review

The contributions add no direct Python runtime package. The separate toolchain
update introduced `ast-serialize` through mypy. The optional sandbox includes
Grok and OpenCode. It uses pinned CLI packages, SHA-512 registry integrity
values, disabled lifecycle scripts and explicit access to provider homes.
[Oh My Pi](modules/omp.md) is supplied separately by the operator.

The [security guide](../SECURITY.md) records dependency checks and the open
Pillow advisory. See the [upgrade notes](release-0.30.md) before deploying.
