# An AI tool prepares an import, only the user confirms it

Pécule is kept up to date with the help of an AI tool that reads the Statements of the brokers and talks to Pécule through an MCP server on the computer or the home network of the user. That tool can only hand over a Prepared import. Nothing is written to the portfolio until the user has seen the preview in Pécule and confirmed it there. The MCP server has no tool that confirms, edits or deletes.

## Considered options

- **Confirm in the conversation.** Fewer steps, but Pécule could not tell the agreement of the user from a call the AI made by itself.
- **Write directly.** Fully automatic, but a wrong quantity would slip into every figure unseen, and a Statement could hide instructions for the AI.
- **Connect to the brokers.** No AI needed, but it means keeping credentials or access tokens, and maintaining one connection per broker.

## Consequences

- Every update ends with a click in Pécule, however automatic the rest becomes.
- The AI tool hands the rows over, but the browser of the user opens the preview: Pécule has to hold them in between. It does so in memory, never in the database (decision 334 in `DECISIONS.md`). The file of a CSV import travels in the page instead (decision 129).
- A Prepared import is lost when Pécule restarts. Nothing of the portfolio is, and the AI tool can hand it over again.
- The reading tools that come later do not change this rule: they read, and never write.
