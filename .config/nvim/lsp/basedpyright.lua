-- Get the Maya python path from the MAYA_PYTHON_PATH environment variable, if set
local function resolve_mayapy()
  local env_path = vim.env.MAYA_PYTHON_PATH
  if env_path and env_path ~= "" and vim.uv.fs_stat(env_path) then
    return env_path
  end
  return nil
end

local python_path = resolve_mayapy()

-- Get the path to LLDB, if it exists.
local extra_paths = {}
if vim.fn.executable("lldb") == 1 then
  local lldb_py = vim.fn.trim(vim.fn.system("lldb -P"))
  if vim.v.shell_error == 0 and lldb_py ~= "" then
    table.insert(extra_paths, lldb_py)
  end
end

return {
  cmd = { "basedpyright-langserver", "--stdio" },
  filetypes = { "python" },
  root_markers = {
    "pyrightconfig.json",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "requirements.txt",
    "Pipfile",
  },
  settings = {
    python = {
      pythonPath = python_path,
    },
    basedpyright = {
      analysis = {
        autoSearchPaths = true,
        typeCheckingMode = "standard",
        diagnosticMode = "openFilesOnly",
        inlayHints = {
          variableTypes = true, -- Show type hints for variables
          functionReturnTypes = true, -- Show return types for functions
          callArgumentNames = "all", -- Show parameter names in function calls ("all", "none", or "partial")
          genericTypes = true,
        },
        extraPaths = extra_paths,
      },
    },
  },
}
