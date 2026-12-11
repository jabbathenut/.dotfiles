-- Safely require the plugin once vim.pack makes it available
local ok, ts = pcall(require, "nvim-treesitter")
if not ok then
  return
end

ts.setup({
  -- Custom target directory for downloaded parsers
  install_dir = vim.fn.stdpath("data") .. "/site",
})

ts.install({
  "bash",
  "bibtex",
  --"c",
  "cmake",
  "cpp",
  "css",
  "diff",
  "doxygen",
  "gitcommit",
  "gitignore",
  "html",
  "javascript",
  "jsdoc",
  "json",
  "latex",
  "lua",
  "luadoc",
  "make",
  "markdown",
  "markdown_inline",
  "ninja",
  "python",
  "query",
  "regex",
  "scss",
  "svelte",
  "tsx",
  "typescript",
  "typst",
  "vim",
  "vimdoc",
  "vue",
  "yaml",
})
