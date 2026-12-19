return {
	"nvimtools/none-ls.nvim",
	dependencies = {
		"nvimtools/none-ls-extras.nvim",
	},
	config = function()
		local null_ls = require("null-ls")

		-- null-ls spawns formatters from PATH (installed via mise)
		null_ls.setup({
			sources = {

				-- Lua
				null_ls.builtins.formatting.stylua,

				-- Shell scripts
				null_ls.builtins.formatting.shfmt.with({
					filetypes = { "sh", "bash", "zsh" },
				}),

				-- SQL files (BigQuery)
				null_ls.builtins.formatting.sqlfluff.with({
					extra_args = { "--dialect", "bigquery" },
				}),

				-- Typst
				null_ls.builtins.formatting.typstyle,
			},
		})
	end,
}
