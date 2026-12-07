-- Safely require the plugins once vim.pack makes them available
local ok_d, d = pcall(require, "dap")
local ok_dui, dui = pcall(require, "dapui")
local ok_dvt, dvt = pcall(require, "nvim-dap-virtual-text")
local ok_lzy, lzy = pcall(require, "lazydev")
local ok_dpython, dpython = pcall(require, "dap-python")
if not (ok_d and ok_dui and ok_dvt and ok_lzy and ok_dpython) then
  return
end

local dap_python_path = vim.fn.expand("$HOME") .. "/.local/share/nvim/mason/packages/debugpy/venv/bin/python"

dui.setup({
  -- By default, dapui packs too many panels on screen and leaves pointer summaries terse.
  -- Pass a configuration table to make variables easier to scan and add a floating hover keymap

  -- Keep only the most useful panels open so Scopes has room to breathe
  layouts = {
    {
      elements = {
        { id = "scopes", size = 0.55 },
        { id = "watches", size = 0.25 },
        { id = "stacks", size = 0.20 },
      },
      position = "left",
      size = 50, -- Wider panel so pointer addresses don't truncate actual values
    },
    {
      elements = {
        { id = "repl", size = 0.5 },
        { id = "console", size = 0.5 },
      },
      position = "bottom",
      size = 10,
    },
  },
  floating = {
    border = "rounded",
    mappings = {
      close = { "q", "<Esc>" },
    },
  },
})

dvt.setup({
  -- Because nvim-dap-virtual-text displays values at the end of lines, long
  -- pointer addresses can push the actual value off-screen. Revise setup to
  -- prioritize showing the dereferenced value cleanly.
  commented = true,
  show_stop_reason = true,
  highlight_changed_variables = true,
  -- Strip noisy pointer memory addresses when a summary/value is available
  display_callback = function(variable)
    -- Removes leading "0x00007fff... " from pointer summaries if present
    local clean_val = variable.value:gsub("^0x%x+%s+", "")
    return " = " .. clean_val
  end,
})

lzy.setup({
  library = { "nvim-dap-ui" },
})

-- ##### DAP ADAPTERS #####

d.adapters.codelldb = {
  type = "server",
  port = "${port}",
  executable = {
    command = "codelldb",
    args = { "--port", "${port}" },
  },
}

d.adapters.debugpy = {
  type = "executable",
  command = dap_python_path,
  args = { "-m", "debugpy.adapter" },
}

-- ##### DAP CONFIGURATIONS #####

-- ## C, C++ ##

-- Base language layout for C, C++
local c_cpp_base_config = {
  {
    name = "Launch",
    type = "codelldb",
    request = "launch",
    program = function()
      -- Interactively asks you for the compiled executable path (e.g., ./a.out)
      return vim.fn.input("Path to executable: ", vim.fn.getcwd() .. "/", "file")
    end,
    cwd = "${workspaceFolder}",
    stopOnEntry = false,
    args = {},
    runInTerminal = true,
  },
  {
    name = "Attach to Process",
    type = "codelldb",
    request = "attach",
    processId = require("dap.utils").pick_process, -- Interactive PID picker
    cwd = "${workspaceFolder}",
  },
}

-- Bind settings to both C and C++ extensions
d.configurations.c = vim.deepcopy(c_cpp_base_config)
d.configurations.cpp = vim.deepcopy(c_cpp_base_config)

-- Add Maya-specific attach configuration only to C++
local lldb_maya_script = vim.fn.stdpath("config") .. "/lldb/maya_qt6.py"
table.insert(d.configurations.cpp, 1, {
  name = "Attach to Maya",
  type = "codelldb",
  request = "attach",
  pid = function()
    return require("dap.utils").pick_process({ filter = "maya" })
  end,
  cwd = "${workspaceFolder}",
  initCommands = {
    "settings set target.preload-symbols false",
    "command script import " .. lldb_maya_script,
    'type summary add --summary-string "(${var.xp}, ${var.yp})" QPoint QPointF',
    'type summary add --summary-string "${var.wd}x${var.ht}" QSize QSizeF',
    'type summary add --summary-string "${var.d.ptr}" QByteArray',
    'type summary add --summary-string "(${var.x}, ${var.y}, ${var.z})" MVector MFloatVector MPoint MFloatPoint',
    'type summary add --summary-string "(${var.r}, ${var.g}, ${var.b}, ${var.a})" MColor',
  },
})

-- ## Python ##

-- Automatically configures the adapter and mappings for 'python' types.
-- Provide the path to a python binary that has the 'debugpy' package installed.
-- On most systems with an active venv or global environment:
dpython.setup("python")

-- ##### USER INTERFACE #####

-- Hook up listeners so the visual layout opens and closes automatically
d.listeners.before.attach.dapui_config = function()
  dui.open()
end
d.listeners.before.launch.dapui_config = function()
  dui.open()
end
d.listeners.before.event_terminated.dapui_config = function()
  dui.close()
end
d.listeners.before.event_exited.dapui_config = function()
  dui.close()
end
