## Neovim 0.12+ C/C++ and Python Development Environment (MacOS)

This configuration includes features that accommodate Maya C++ and Python plugin development.

### Install Core Items

#### Homebrew

Install Homebrew:

```zsh
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Execute the following cli commands:

```zsh
echo >> /Users/jabba/.zprofile
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> /Users/jabba/.zprofile
eval "$(/opt/homebrew/bin/brew shellenv)"
```

#### CMake

Install CMake with Homebrew:

```zsh
brew install cmake
```

#### Git

Install Git with Homebrew:

```zsh
brew install git
git config --global user.name "jabbathenut"
git config --global user.email grimesje@protonmail.com
git config --global core.editor nvim
git config --global init.defaultBranch main
git config --global core.excludesfile ~/.gitignore_global
```

#### Ninja

Install Ninja with Homebrew:

```zsh
brew install ninja
```

#### GNU Stow

Install GNU Stow with Homebrew:

```zsh
brew install stow
```

### Install Dotfiles

#### Dotfiles

Install Dotfiles from repository:

```text
Note: copy from repository location to home directory
```

### Install Terminal Items

##### Nerd Font

Install Nerd Font with Homebrew:

```zsh
brew install --cask font-jetbrains-mono-nerd-font
```

##### Starship

Install Starship with Homebrew:

```zsh
brew install starship
```

Add the following to .zshrc:

```zsh
# Starship (custom terminal prompt)
export STARSHIP_CONFIG=~/.config/starship/starship.toml
eval "$(starship init zsh)"
```

##### Ghostty

Install Ghostty with Homebrew:

```zsh
brew install --cask ghostty
```

##### Eza

Install Eza with Homebrew:

```zsh
brew install eza
```

Add the following to .zshrc:

```zsh
# Eza (better ls)
alias ls="eza --icons=always"
```

##### Zoxide

Install Zoxide with Homebrew:

```zsh
brew install zoxide
```

Add the following to .zshrc:

```zsh
# Zoxide (better cd)
eval "$(zoxide init zsh)"
alias cd="z"
```

##### tree

Install tree with Homebrew:

```zsh
brew install tree
```

##### Yazi (Terminal File Manager)

Install Yazi and it's dependencies with Homebrew:

```zsh
brew install yazi
brew install --cask font-jetbrains-mono-nerd-font
brew install ffmpeg sevenzip jq poppler fd ripgrep fzf zoxide resvg imagemagick
```

Add the following to .zshrc:

```zsh
### YAZI START ###
# Set Yazi default editor
export EDITOR="nvim"

# Shell wrapper function that provides the ability to change the
# current working directory when exiting Yazi.
function y() {
	local tmp="$(mktemp -t "yazi-cwd.XXXXXX")" cwd
	yazi "$@" --cwd-file="$tmp"
	if cwd="$(command cat -- "$tmp")" && [ -n "$cwd" ] && [ "$cwd" != "$PWD" ]; then
		builtin cd -- "$cwd"
	fi
	rm -f -- "$tmp"
}
### YAZI END ###
```

### Symlink Dotfiles (Must occur before Python and Neovim installations)

Symlink Dotfiles using Stow:

```zsh
cd ~/.dotfiles
stow .
```

### Install Python and Related Items (Must be done after dotfiles symlink)

Install prerequisites:

```zsh
brew install openssl@3 readline sqlite3 xz zlib tcl-tk
```

Install pyenv and pyenv-virtualenv

```zsh
brew install pyenv
brew install pyenv-virtualenv
```

Add the following to .zshrc

```zsh
# pyenv and pyenv-virtualenv
export PYENV_ROOT="$HOME/.pyenv" >> ~/.zshrc
[[ -d $PYENV_ROOT/bin ]] && export PATH="$PYENV_ROOT/bin:$PATH" >> ~/.zshrc
eval "$(pyenv init -)" >> ~/.zshrc
eval "$(pyenv virtualenv-init -)" >> ~/.zshrc
```

Close terminal and reopen to adopt new .zshrc settings

Install current python version and set it to the global version (must be \<3.14 to meet cmake-language-server requirements)

```zsh
PYTHON_BUILD_HOMEBREW_OPENSSL_FORMULA=openssl@3 pyenv install 3.13.x
pyenv global 3.13.x
```

Install virtual environment for Neovim

```zsh
pyenv virtualenv 3.13.x neovim-env
pyenv activate neovim-env
pip install pynvim
pyenv deactivate
```

Install `mdformat` and related support plugins into the Neovim virtual environment

```zsh
pyenv activate neovim-env
pip install mdformat mdformat-obsidian mdformat-ruff mdformat-beautysh mdformat-config mdformat-web mdformat-simple-breaks mdformat-frontmatter mdformat-footnote mdformat-gfm-alerts
pyenv deactivate
```

### Install Neovim and Related Items

#### Neovim and it's dependencies

Install Neovim with Homebrew:

```zsh
brew install neovim
```

Install Neovim Configuration Dependencies with Homebrew:

```zsh
brew install node
brew install ripgrep
brew install tree-sitter-cli
brew install lazygit
brew install rust
```

### Neovim Configuration Description

#### LSPs

The LSP configurations are stored in the ~/.config/nvim/lsp directory. Configurations located this directory are loaded automatically by Neovim. They are then enabled and enhanced in the ~/.config/nvim/lua/config/lspconfig.lua file.

- basedpyright
- clangd
- cmake-language-server (aka cmake)
- lua-language-server (aka luals)
- marksman
- ruff

#### Formatters/Linters

- beautysh
- clang-format
- cmakelang
- markdownlint-cli2
- mdformat (plugins: obsidian, ruff, beautysh, config, web, simple_breaks, frontmatter, footnote, gfm_alerts)
- prettierd
- ruff
- stylua

Note: Markdown formatting and linting is designed to work hand-in-hand with SoloMD and GitHub.

#### Debuggers

- codelldb (C/C++)
- debugpy (Python)

Debugging is set up to accommodate Maya C++ and Python plugin development, including Maya's Qt 6 binaries. There are a number of pretty printer formatters for both Maya and Qt. As well, the DAP UI provides layouts for three scenarios: Launch, Attach to Process and Attach to Maya.

#### LSP-Related Plugins

- mason.nvim
- mason-tool-installer.nvim
- blink.cmp (completion)
- conform.nvim (formatting)
- nvim-lint (linting)
- nvim-dap (debugging)

#### Quality of Life Plugins

There are several "quality of life" plugins that are not listed here, as they will likely change frequently. They can, however, be easily identified in the ~/.config/nvim/lua/plugins directory.
