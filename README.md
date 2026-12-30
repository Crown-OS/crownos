# CrownOS

This is the base workspace for CrownOS. It contains the component submodules,
the shared compiler configuration and the Linux profile assistant. The
profile release builder uses PGO and LLVM BOLT for both Linux programs.

- [Build and qualify installation images and native migration assistants](docs/distribution.md)
- [Choose a profile and migrate an existing Linux install](platforms/README.md)
- [Build and release the x86, Mac and Snapdragon profiles](docs/platforms.md)

## Component development

```sh
git clone https://github.com/Crown-OS/crownos.git
cd crownos
just setup crowndock # setup the environment for crowndock development with its dependencies
just status
just run crowndock # build and run crowndock; just run crownpaper/crownpaper-video for a second binary
```

- [CONTRIBUTING.md](CONTRIBUTING.md) tells you how to set up, build and send a change.
- [CLAUDE.md](CLAUDE.md) (also `AGENTS.md`) gives the code and layout rules.
- `.claude/skills/` has the agent skills: work on a component, ship it in the
  ISO, release it.

Licensed under either of [Apache License 2.0](LICENSE-APACHE) or
[MIT](LICENSE-MIT) at your option.
