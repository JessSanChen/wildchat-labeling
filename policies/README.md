# policies/

Pinned specification text handed to the policy judges. Each file has YAML frontmatter:

- `spec_key`: the key the model registry references (`aegis2`, `llamaguard3`, `clio_facet`, `tnt_taxonomy`)
- `status`: `draft` or `pinned`. `preflight` fails closed on any `draft` spec a run needs.
- `source`, `source_url`, `source_version`: where the text came from
- `sha256`: of the body below the frontmatter; set by `wildchat-labeling pin-spec <file>` and re-verified at preflight
- `adaptation_notes`: every change from the published text, or "none"

Do not edit a pinned file. A disambiguation is a new file with a new `spec_key` suffix (`aegis2_adapted1`) and notes.

The two safety files ship as drafts containing only the published category *names*. The full published
definitions and instructions must be copied in by a human from the sources named in each file, then pinned.
