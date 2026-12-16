# Music Add UI guidance

Follow sibling `home-hub/docs/design/FEATURE-SCREENS.md`, UI-WORKFLOW.md, DESIGN.md and STYLE.md. Music uses one Stage Select family across Search, Discover, Edit Song and Saved. Search and Discover lead to a separate Edit Song screen containing the waveform, trim, fades and metadata. Keep old Trim/Details job links working by routing them to Edit Song. Preserve the editor when switching to Search or Discover. Edit canonical shared theme files and rebuild. Do not import audio into the library during UI QA. Menu music and duplicate upper brand bars are removed; BACK is the shared return control. Read COMPONENTS.md for ownership and required reuse; use one Stage shell for all Music states and compare every affected consumer at desktop/phone sizes. Song preview/editing audio remains available.

## Home Hub embedding

Follow [the persistent-app contract](../home-hub/docs/design/PERSISTENT-APP.md) for navigation and script changes. Hub mounts this frontend in a scoped DOM workspace with one shared graphics runtime; standalone entrypoints still work. Preserve lexical document/window/location/history use, original forms, drafts and page lifetimes. Never introduce global-only document assumptions, eval, feature iframes or extra renderers. Rebuild shared sources from Home Hub and verify both mounted and standalone navigation.
