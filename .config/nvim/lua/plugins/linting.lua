-- Safely require the plugin once vim.pack makes it available
local ok_lint, lint = pcall(require, "lint")
if not ok_lint then
  return
end

lint.linters_by_ft = {
  markdown = { "markdownlint-cli2" },
}

lint.linters["markdownlint-cli2"].args = {
  "--config",
  os.getenv("HOME") .. "/.markdownlint.jsonc",
  "--",
}

vim.api.nvim_create_autocmd({ "BufEnter", "BufWritePost", "InsertLeave" }, {
  group = vim.api.nvim_create_augroup("MarkdownLinting", { clear = true }),
  callback = function()
    if vim.bo.filetype == "markdown" and vim.api.nvim_buf_get_name(0) ~= "" then
      lint.try_lint()
    end
  end,
})
