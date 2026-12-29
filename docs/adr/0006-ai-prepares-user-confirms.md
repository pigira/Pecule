# An AI tool prepares an import, only the user confirms it

Pécule is kept up to date with the help of an AI tool that reads the Statements of the brokers and talks to Pécule through an MCP server on the computer or the home network of the user. That tool can only hand over a Prepared import. Nothing is written to the portfolio until the user has seen the preview in Pécule and confirmed it there. The MCP server has no tool that confirms, edits or deletes.

## Considered options

- **Confirm in the conversation.** Fewer steps, but Pécule could not tell the agreement of the user from a call the AI made by itself.
- **Write directly.** Fully automatic, but a wrong quantity would slip into every figure unseen, and a Statement could hide instructions for the AI.
- **Connect to the brokers.** No AI needed, but it means keeping credentials or access tokens, and maintaining one connection per broker.

## Consequences

- Every update ends with a click in Pécule, however automatic the rest becomes.
- A Prepared import has to be kept until it is confirmed or discarded. The previews of CSV files are not stored (decision 129 in `DECISIONS.md`): this is an exception to it.
- The reading tools that come later do not change this rule: they read, and never write.
