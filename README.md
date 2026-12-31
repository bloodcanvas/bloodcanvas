<div align="center">

# Blood Canvas

**Say the idea. Get the screens.**<br>
A design canvas you share with AI. It drafts, you decide, and every layer stays editable.

[Website and demo](https://bloodcanvas.com) · [中文](README.zh-CN.md)

<img src="docs/shots/demo.gif" width="100%" alt="A chat asks for three screens. Eighteen AI cursors draw them on the canvas at the same time.">

<sub>The demo on the website, sped up.</sub>

</div>

> [!NOTE]
> In development. There is no public release yet, and the interface is in Chinese for now.

## What it does

- **Say it, see it.** Describe an app or a web page. AI drafts the screens and links their buttons.
- **Change one thing.** Select a layer and ask for a change. You see what would change, then use it or discard it. One undo takes it back.
- **Play it.** Click through the prototype, or export one HTML file that opens offline. Reviewers can comment on it without installing anything.
- **Hand it over.** The exported page holds sizes, colors, links and acceptance criteria that a coding agent can read.
- **Stay local.** Drawing, playing and exporting need no account and no model. What you send to an assistant goes to the model service it uses.

## Build it

You need [Blood](https://github.com/anomalyco/blood) 0.0.26 and [FastBlood](https://github.com/fastagi/fastblood) next to this repository.

```sh
export PATH="$HOME/.blood/bin:$PWD/../fastblood/bin:$PATH"
fastblood check   # checks and tests
fastblood dev     # runs the app and restarts it after every change
```

The Mac app with its own local server also needs the Xcode command line tools and Python 3. It runs on Apple silicon with macOS 15 or later.

```sh
python3 -B platform/macos/build.py
open build/macos/BloodCanvas.app
```

There are guides for [macOS](platform/macos/README.md), [web](platform/web/README.md) and [iOS](platform/ios/README.md). They are in Chinese.

## Use it from your coding agent

Plugins for Codex and Claude Code let you ask for screens in the chat where you write code. The draft shows up on your canvas, and only you can accept it. See [plugins](plugins/README.md).

## Where things are

| Folder | What it holds |
|---|---|
| `app` | The editor: its state, messages and screens |
| `engine` | The scene, layout, hit tests and display list |
| `product` | The project file and diagrams |
| `tools` | The local server, team server, evaluations and benchmarks |
| `platform` | What each platform adds |
| `examples` | Projects to open and prototypes to click |

Read [CONTRIBUTING.md](CONTRIBUTING.md) before you change code, and [SECURITY.md](SECURITY.md) to report a security problem.

## License

Blood Canvas is **source-available**, not open source. In short:

| You may, for free | You may not, without a commercial license |
|---|---|
| Use it at work, also in a business that makes money | Sell it, or a changed version of it |
| Run it on your own servers and change it for your company | Offer it as a paid hosted service, or build it into a product you charge for |
| Sell what you design with it, also to clients | Remove or cover our name and logo |

[LICENSE.md](LICENSE.md) has the full terms and is what counts. Third-party parts keep their own licenses, listed in [licenses](licenses).
