# Tokenless for CodeBuddy

This adapter targets CodeBuddy Code's plugin Hook API and the plugin system
used by the local CodeBuddy application. Model-visible PostToolUse replacement
has been verified against CodeBuddy Code CLI 2.135.0.

Supported:

- Tool Ready through `PreToolUse`.
- RTK shell-command rewriting through CodeBuddy's `modifiedInput` field.
- Response compression through PostToolUse `updatedToolOutput` replacement.
- TOON encoding for JSON text when it is smaller than the compressed JSON.
- Reversible Stash markers for response content truncated by Tokenless.
- Environment-error attribution through additive `additionalContext` only.
- Thrown tool-error attribution through CodeBuddy's `PostToolUseFailure` event.
- Session-start runtime diagnostics.

Not currently available through CodeBuddy's plugin hooks:

- Schema compression. No documented before-model tool-definition mutation hook
  is currently available.

The adapter never appends compressed content beside the original. If
`updatedToolOutput` cannot be produced safely, or compression does not reduce
the result, the PostToolUse hook fails open and CodeBuddy keeps the original.

Install the Tokenless runtime first, install this adapter, and then run
`/reload-plugins` in CodeBuddy or restart the application/CLI session.
