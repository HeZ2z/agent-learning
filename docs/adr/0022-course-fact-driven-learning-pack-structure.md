# Course fact source drives learning pack structure

**Status: accepted**

1.0 keeps the full 11-node learning path visible, but does not eagerly create learning packs for every node. Path generation creates or ensures a learning pack only for `nextActionTargetNodeId`; other available nodes generate their pack lazily when the student opens that node. Node opening is atomic: if the pack already exists or is generated successfully, the node may become `in_progress`; if generation fails, the open action fails synchronously, the node remains `available`, and the frontend stays on the path page with a retry path. Node completion and advancement must not pre-generate the next node's pack, because failure to build the next resource should not invalidate the current node's completion.

Learning pack structure is owned by the repository-managed course fact source, not by module-name heuristics or LLM output. In 1.0 the `resourceTemplateRefs` field is the structural anchor for code resources: `static/code_lab/...` maps to `code_lab`, and `static/code_case/...` maps to `code_case`. A node must have exactly one structured code resource of those two forms; zero or multiple code-resource refs are schema errors. The matching `practice_config_ref` must define the same structured practice type, so the learning-pack display surface and the practice scoring surface cannot drift.

This keeps the current implementation scope narrow: `resourceTemplateRefs` must decide the structured resource type and source anchors, but a full template rendering system is deferred. Static content, LLM-generated note/card/quiz content, and practice configuration can continue to provide the concrete learning text and scoring material. `practice_config_ref` is not exposed as a student-facing source reference; ordinary resources cite knowledge nodes, while code resources cite their structural template anchor and relevant knowledge nodes.

The main trade-off is that opening a node may fail before the student reaches the learning page. We accept that because an empty or half-open learning page would spread failure handling into the workspace, resource feedback, conversation, and practice entry. Keeping node opening atomic gives the backend one seam for pack availability and keeps the frontend from inventing a third "opened but no pack" state.

Consequences:

- Course fact source validation must check resource-template prefix, structured-code cardinality, missing structured code resources, explicit reference mismatches, and consistency with practice config before runtime use. These static invariants fail at backend startup or CI, not during a student's node-opening request.
- The course fact loader remains a schema validator and structural-anchor producer. It parses `resourceTemplateRefs`, maps whitelisted prefixes to a lightweight course-fact resource type, and returns typed anchors such as `{ resource_type, template_path }`, but it does not open template files, parse template content, or cache rendered templates.
- The lightweight course-fact resource type is intentionally narrower than the runtime `ResourceType`: for 1.0 anchors it only supports `code_lab` and `code_case`. Learning-pack generation owns the explicit mapping from that course-fact type to runtime/API resource types.
- The loader exposes the anchor as an optional single value on loaded node facts, not as a list. `None` means the node has no structured code resource; a non-null value means exactly one. The 11 nodes in the 1.0 path sample must validate to the non-null case during loading, or the course fact source is invalid and startup should fail. Non-path nodes or pure knowledge nodes may use `None`.
- Downstream services should consume the typed anchor rather than reparsing raw `resourceTemplateRefs`. The raw list remains part of the repository-managed course fact files, not the preferred cross-service contract.
- Learning-pack generation has a non-null anchor precondition. If a caller passes loaded node facts with `template_anchor=None`, that is a caller error, not a valid request to generate a note/card/quiz-only pack.
- Template-file existence, template parseability, and learning-pack content generation are instance-time failures. They fail the synchronous node-opening action for that node only.
- Path planning and pack generation must stop deriving `code_lab` versus `code_case` from `node.module`.
- Implementation should first land the typed-anchor contract and static course fact validation, then remove module-name-based resource selection, and only then add lazy learning-pack generation on node open.
- `code_case` completion remains on the formal node-practice seam: it can be lightweight, but node completion comes from practice submission and the practice gate, not from a resource-completion button inside the pack.
- Resource generation failures during lazy node opening are synchronous business failures, not async tasks.
