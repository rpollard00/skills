# Design discipline

Use this priority order to diagnose and create UI. It is an independently written working discipline informed by practical interface-design literature, including Adam Wathan and Steve Schoger's *Refactoring UI*. It is not a substitute for the book. When a prepared licensed reference cache is available, complete the targeted consultation in [PDF-REFERENCE.md](PDF-REFERENCE.md) instead of relying on this summary or model memory alone.

## Compose from the task

For new UI or an authorized redesign, choose content before choosing the page shell or component arrangement:

1. Identify the primary user task and representative data. Select the facts, controls, and outcomes needed to complete it.
2. Group content by the question or action it supports. Place each fact where users need it, including relevant detail and recovery contexts.
3. Set the hierarchy and interaction for each group. Decide what needs a label, value, action, or explanation before writing the copy.
4. Define what each consequential state makes available, unknown, or actionable. Choose components that express those relationships instead of filling a predetermined set of slots.

Establish the primary task region with realistic content before elaborating the surrounding page.

For every visible addition or change to existing UI, inspect the parent task region and its neighboring controls first:

1. Identify the task the change supports and the existing primary action.
2. Choose its hierarchy, placement, and relationship to nearby content before implementing it.
3. Compare integration into an existing group with scoped local regrouping. Do not append a row, banner, or panel by default.
4. Check the resulting composition with representative content and relevant states, not just the new element in isolation.

Reuse accepted shells, components, and project rules. Local regrouping must serve the requested change within its authorized scope. Repairs do not authorize restyling, and parity work must preserve its baseline. Report broader composition problems without changing them.

These choices do not require a separate document, mockup, or approval gate. Carry consequential choices into the caller's existing plan or implementation brief when useful.

## Rendered evidence first

A source value is not a visual result. Cascades, inherited styles, fonts, content density, viewport size, and neighboring elements determine what users see.

- Inspect the running interface when possible.
- Diagnose observable effects before you prescribe source edits.
- Compare changes under identical rendered conditions.
- Treat static-analysis findings as leads, not visual defects by definition.

## Priority order

Work from structural questions toward decoration. Do not polish a hierarchy that is still wrong.

### 1. User task and content

Use real domain language and representative data. Labels identify controls and values. Actions name outcomes. Add explanation only for a specific ambiguity, consequence, or recovery need. Optional component slots do not require text.

Implementation constraints do not belong in UI copy.

Avoid **UI filler**: unnecessary labels or generic framing around otherwise clear content. Short or technically accurate text can still be filler. Omit:

- Implementation narration and abstract disclaimers, including lists of unrelated things that correctly labeled data does not measure.
- Redundant introductions ("happy talk"), vague section summaries, and explanations that duplicate visible information.
- Instructions that merely describe obvious controls.
- Instructions that do not apply in the current state.
- Copy that reads like marketing material, when marketing is not a goal.

Preserve required form labels, accessible names, warnings, consequential uncertainty, accessibility text, task information, and recovery. Keep repetition that serves a separate task context. Do not replace deleted text without a user need.

Present data in the user's terms with the required precision and units. Preserve identifiers needed for lookup or communication. Raw fields, literal nulls, and duplicate formats need a task-specific purpose.

### 2. Information and visual hierarchy

- What should attract attention first, second, and third?
- Does the order survive grayscale and squint tests?
- Are secondary labels, metadata, and actions competing with primary content?
- Are size, weight, contrast, and placement working together deliberately rather than all being maximized?

De-emphasize to emphasize. Not every important distinction requires making its primary element larger.

### 3. Composition, grouping, and spacing

- Do proximity and alignment express relationships?
- Is space within a group smaller than space between groups?
- Is the page filling width merely because width is available?
- Does the layout match content and task rather than a default grid?
- Is density appropriate for expertise and frequency of use?

Preserve density appropriate to the task, expertise, and frequency of use. More space is not automatically better. A constrained spacing scale is a decision aid, not a ban on optical correction.

Separate content selection from its presentation. A card can group useful content yet use too much space. A sidebar can provide suitable navigation yet need different treatment at narrow widths. Adjust dimensions, spacing, grouping, or order when the content is useful but the composition obstructs the task. An item below the initial viewport is not, by itself, evidence of filler.

For controls and repeated rows, choose geometry deliberately:

- Size controls for their content, priority, and input mode. Keep peer heights, padding, and hit areas consistent where they serve the same role.
- Align labels, values, icons, and actions on intentional baselines or edges. Check mixed text lengths and multiline rows.
- Define which elements grow, wrap, truncate, or move to another row. Preserve access to essential values and actions.
- Verify reflow with realistic long labels, names, identifiers, and localized text at relevant narrow and wide widths. Include zoom or text resizing when it affects the change.

Accept the composition only when this content remains readable and actionable, without accidental overflow, clipping, collisions, or lost hierarchy.

#### Modals and dialogs

Keep modal geometry stable across every interaction and state transition. Reuse the project's accepted modal tokens and primitives first. When the project defines no modal scale, apply the defaults that follow:

- **Width:** Choose a fixed width from the project's semantic modal scale, bounded only by narrow viewports. When no scale exists, default to `sm: 400px`, `md: 540px`, and `lg: 720px`. For wider tasks (for example, diffs, media previews, or dense tables), add a named tier such as `xl` or `fullscreen` to the modal primitive. Never use `fit-content`, arbitrary one-off widths, or width changes between ordinary states.
- **Structure:** Build each modal as a 3-part flex column with a sticky header, scrollable body (`overflow-y: auto`), and sticky footer. Cap total modal height with the project limit, or default to `max-height: 85vh`.
- **Multi-step, tabbed, and loading states:** Lock a consistent height (or `min-height`) across steps, tabs, and loading states so footer buttons never shift vertically.
- **Dynamic single-view forms:** Anchor the modal from the top (using the project offset, or default to `10vh` top margin) instead of vertical centering. Validation errors and accordions then expand downward. The header and focused inputs stay in place.
- **Major content transitions:** When a modal switches to completely different content, animate any necessary resize with an `ease-out` or `ease-in-out` transition. Honor `prefers-reduced-motion`. Keep top anchoring so the header stays stationary while the container resizes downward.

### 4. Typography

- Is line length comfortable for the reading task?
- Do type size, weight, line height, and letter spacing form a coherent scale?
- Are headings and body copy tuned for their different jobs?
- Are baselines and text edges aligned where the eye expects them?
- Are too many fonts or weights creating noise?

Typography carries hierarchy before color is added.

### 5. Color and contrast

- Does the interface work before brand color does the hierarchy's job?
- Are neutral, primary, and semantic colors systematic enough for actual product states?
- Does colored text remain legible on colored surfaces?
- Is meaning available without color alone?
- Do foreground and background pairs meet the project's accessibility target?

Do not create arbitrary shades because an existing shade is slightly inconvenient. Do not preserve a token scale that fails in real composition merely for mathematical neatness.

### 6. Surfaces, borders, and depth

- Is separation necessary, or would spacing or background contrast work better?
- Are borders used around everything by default?
- Does elevation correspond to actual layering and interaction?
- Are shadows consistent with an implied light source?
- If every element floats, which one is actually elevated?

For each container, ask what relationship or interaction becomes unclear if it disappears. Prefer the least decoration that makes structure clear. Do not add cards, banners, or dashboard panels just to fill a layout.

### 7. Images and icons

- Does imagery carry useful content or generic decoration?
- Are crops, aspect ratios, and intended display sizes controlled?
- Does text remain legible over variable images?
- Are icon style, stroke, size, and alignment coherent?
- Are user-uploaded and missing assets handled?

### 8. States, responsiveness, and motion

- Does the composition survive realistic narrow and wide widths?
- Are loading, empty, error, disabled, selected, hover, and focus states designed rather than inherited accidentally?
- Does long or localized text break the intended hierarchy?
- Does motion explain cause, continuity, or status?
- Is reduced motion respected?

An empty dataset has different recovery options from a filter that matches nothing. Preserve filters or reset controls that can recover results. Remove data-dependent controls and framing that cannot help in the current state. A known zero can still answer a useful question; missing or unavailable data must not masquerade as zero. Keep the explanation near the affected value or recovery action rather than filling the page with repeated warnings.

For modals and dialogs, verify state transitions against [Modals and dialogs](#modals-and-dialogs). Loading, step, tab, validation-error, and accordion changes must keep headers, focused inputs, and footer buttons stationary.

## Local versus systemic change

A recurring visual symptom can originate at different levels:

- **Content.** Order, labels, density, or missing information.
- **Composition.** One screen combines sound primitives poorly.
- **Primitive.** A reusable control or pattern encodes the wrong hierarchy.
- **Token.** The available choices make inconsistency likely.
- **Asset.** Imagery or icon treatment breaks the system.
- **Interaction and state.** The default looks correct but behavior states do not.

Require repeated evidence before you call a problem systemic. When the cause is systemic, validate the proposed system change on one representative production composition before broad migration.

A reusable opportunity can already exist inside a tightly coupled screen element. Treat it as an embedded pattern, not automatically as a reusable primitive. Offer promotion only when its current usage and the proposed refined usage are two concrete consumers of the same semantics, states, and invariants. Also require a small interface that hides meaningful design or behavior complexity. Otherwise keep the composition local instead of extracting cosmetic flags.

## Personality and context

Do not default to a generic agent aesthetic: purple gradients, uniformly rounded cards, excessive shadows, ornamental blobs, sparse dashboard tiles, or every section inside a container.

Establish contextual dials instead:

- formal ↔ casual
- reserved ↔ expressive
- spacious ↔ dense
- familiar ↔ distinctive
- editorial ↔ utilitarian

These are not independent style controls. A trusted financial workflow, a children's learning app, and an expert operations console need different evidence of quality.

## Accessibility floor

At every phase, preserve or improve:

- semantic structure and accessible names
- visible keyboard focus
- usable keyboard order
- sufficient contrast
- non-color status cues
- touch target size appropriate to platform
- zoom and text resizing
- reduced-motion preferences
- understandable errors and state changes

An attractive inaccessible mockup is not a viable direction.

## Practical visual tests

Use these as observations, not scores:

- **Squint or blur.** Does the intended attention order remain?
- **Grayscale.** Is color compensating for weak hierarchy?
- **Reading order.** Does the eye encounter information in task order?
- **Proximity.** Are group relationships unambiguous?
- **Density.** Does representative content still fit the composition?
- **Edge cases.** Do long text, missing assets, and error states remain coherent?
- **Repetition.** Does the same treatment mean the same thing across surfaces?

Do not produce a numeric design score. State the evidence, consequence, confidence, and decision that follows.
