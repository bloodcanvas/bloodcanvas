# diagram

Turns Mermaid text into ordinary nodes and connectors of an `engine.Scene`.

- `parse(text)` tells what is wrong, with line numbers. An error refuses the whole text; with a warning the rest is drawn.
- `create(scene, text, place, measure)` gives the steps that draw it in a new frame.
- `update(scene, root, text, measure)` gives the steps that make an existing frame say `text`.
- `source_of(scene, root)` gives the text of a frame.

`measure` is the same function as for `engine.layout`. Each result is one transaction, so one undo takes it back.

## What an update keeps

Elements are matched by their name in the text, and links and messages by their ends and wording, then by order.
What matches keeps its ID. Position, size, color and line shape changed by hand stay, as do nodes that people added.
Something removed by hand stays away until its own text changes; `Change.kept_out` names it. New nodes avoid moved
ones, and lines next to a moved node are routed anew. A wording edited on the canvas stays until the text changes there.

The frame remembers its text and what was last written in `Node.source`. A pasted copy of a frame can't be updated:
its memory names the nodes of the original.

## Syntax

`%%` starts a comment line. `<br/>` breaks a line, `#quot;` and `#9829;` are characters, quotes allow any text.

| Diagram | Drawn |
|---|---|
| `flowchart` / `graph` | Directions `TD` `TB` `BT` `LR` `RL`; `[box]` `(round)` `([pill])` `((circle))` `{decision}` `{{hexagon}}` `[(database)]` `[[module]]` `[/slanted/]`; `-->` `---` `-.->` `==>` `--o` `--x` `<-->` `~~~`, longer for more distance; `-->\|text\|` and `-- text -->`; chains, `&`, `;`; nested `subgraph id [title]` … `end`, also as ends of links |
| `sequenceDiagram` | `participant` / `actor` with `as`; `->` `-->` `->>` `-->>` `-x` `--x` `-)` `--)` `<<->>` `<<-->>`; `Note left of` / `right of` / `over A,B`; `alt`/`else`, `loop`, `opt`, `par`/`and`, `critical`/`option`, `break`; `autonumber`, `title` |
| `erDiagram` | `\|\|` `\|o` `}\|` `}o` with `--` or `..`; label optional; `ENTITY["title"] { type name PK, FK "note" }`; `direction` |

Drawn with a warning: other flowchart shapes (as the nearest one), `style`, `classDef`, `class`, `linkStyle`, `click`,
`:::`, `direction` in a subgraph, `%%{init}%%`, front matter, `activate`, `rect`, `box`, `links`, `destroy`.
Anything else is an error. An `actor` is a pill, not a stick figure.

Limits: 256 KiB of text, 2000 nodes, 4000 links or events, 100 participants, 200 attributes an entity, 2000 bytes a
label, 16 levels.

## Speed

`blood bench product/diagram`, M4 Max, with a trivial `measure`, median: create 100 nodes 0.9 ms, 500 nodes 4.6 ms,
1000 nodes 10 ms, 1000 nodes in 100 subgraphs 61 ms; add one node to 1000 about 18 ms; 2000 nodes with 4000 random links 45 ms.
