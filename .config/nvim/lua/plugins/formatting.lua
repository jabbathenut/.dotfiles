-- Safely require the plugin once vim.pack makes it available
local ok, cform = pcall(require, "conform")
if not ok then
  return
end

cform.setup({
  formatters_by_ft = {
    c = { "clang-format" },
    cmake = { "cmake_format" },
    cpp = { "clang-format" },
    json = { "prettierd", "prettier", stop_after_first = true },
    lua = { "stylua" },
    markdown = { "mdformat", "injected" },
    python = { "ruff_fix", "ruff_organize_imports", "ruff_format" },
    typescript = { "prettierd", "prettier", stop_after_first = true },
    yaml = { "prettierd", "prettier", stop_after_first = true },
    zsh = { "beautysh" },
  },
  formatters = {
    ["clang-format"] = {
      command = "clang-format",
      args = {
        "--style=file",
      },
    },
    mdformat = {
      command = vim.fn.expand("~/.pyenv/versions/neovim-env/bin/mdformat"),
    },
    injected = {
      options = {
        ignore_errors = true,
        lang_to_formatters = {
          bash = {},
          css = {},
          html = {},
          javascript = {},
          json = {},
          python = {},
          sh = {},
          yaml = {},
        },
      },
    },
  },
  format_on_save = {
    lsp_fallback = true,
    async = false,
    timeout_ms = 1000,
  },
})
