return {
	-- Mason plugin to manage LSP servers
	{
		"williamboman/mason.nvim",
		config = function()
			require("mason").setup({
				ui = {
					border = "rounded",
				},
			})
		end,
	},
	-- Mason-LSPconfig to simplify LSP server installation
	{
		"williamboman/mason-lspconfig.nvim",
		config = function()
			require("mason-lspconfig").setup({
				ensure_installed = {
					"lua_ls",
					"pyright",
					"ts_ls",
					"dockerls",
					"tinymist",
				},
			})
		end,
	},
	-- LSP configuration
	{
		"neovim/nvim-lspconfig",
		config = function()
			-- Diagnostics
			vim.diagnostic.config({
				virtual_text = true, -- Inline error messages
				float = { border = "rounded" }, -- Floating popups
				severity_sort = true, -- Sort diagnostics by severity
			})

			-- Configure TypeScript compiler without formatting collision
			vim.lsp.config("ts_ls", {
				on_attach = function(client)
					client.server_capabilities.documentFormattingProvider = false
				end,
			})

			-- Configure ruff (Python LSP) via PATH binary
			vim.lsp.config("ruff", {
				cmd = { "ruff", "server" },
				filetypes = { "python" },
				root_markers = { "pyproject.toml", "ruff.toml", ".ruff.toml", ".git" },
			})

			-- Configure taplo (TOML LSP) via PATH binary
			vim.lsp.config("taplo", {
				cmd = { "taplo", "lsp", "stdio" },
				filetypes = { "toml" },
				root_markers = { "taplo.toml", ".taplo.toml", ".git" },
			})

			-- Configure rumdl (Markdown LSP) via PATH binary
			vim.lsp.config("rumdl", {
				cmd = { "rumdl", "server" },
				filetypes = { "markdown" },
				root_markers = { ".git", ".rumdl.toml" },
			})

			-- Configure oxlint for JS/TS lint diagnostics
			vim.lsp.config("oxlint", {
				cmd = { "oxlint", "--lsp" },
				root_dir = function(bufnr, on_dir)
					on_dir(
						vim.fs.root(
							vim.api.nvim_buf_get_name(bufnr),
							{ ".oxlintrc.json", ".oxlintrc.jsonc", "package.json", ".git" }
						)
					)
				end,
			})

			-- Configure oxfmt for JS/TS/JSON/YAML formatting (exclude markdown & toml)
			vim.lsp.config("oxfmt", {
				cmd = { "oxfmt", "--lsp" },
				root_dir = function(bufnr, on_dir)
					on_dir(
						vim.fs.root(
							vim.api.nvim_buf_get_name(bufnr),
							{ ".oxfmtrc.json", ".oxfmtrc.jsonc", "package.json", ".git" }
						)
					)
				end,
				filetypes = {
					"javascript",
					"javascriptreact",
					"typescript",
					"typescriptreact",
					"json",
					"jsonc",
					"json5",
					"yaml",
					"html",
					"vue",
					"handlebars",
					"css",
					"scss",
					"less",
					"graphql",
				},
			})

			-- Enable Mason-installed servers plus PATH-based dual-purpose servers
			local servers = require("mason-lspconfig").get_installed_servers()
			vim.lsp.enable(servers)
			vim.lsp.enable({ "ruff", "taplo", "rumdl", "oxlint", "oxfmt" })

			-- Function to organize imports and format
			local function format_and_save()
				local bufnr = vim.api.nvim_get_current_buf()

				-- Skip if not a normal file buffer (file explorer, terminal, etc.)
				if vim.bo[bufnr].buftype ~= "" then
					return
				end

				-- Skip if buffer is not modifiable
				if not vim.bo[bufnr].modifiable then
					return
				end

				-- Skip if buffer has no filename (unnamed scratch buffer)
				local bufname = vim.api.nvim_buf_get_name(bufnr)
				if bufname == "" then
					return
				end

				local ft = vim.bo[bufnr].filetype

				-- Helper: organize imports first (async)
				local function organize_imports(callback)
					if ft ~= "python" then
						callback()
						return
					end

					vim.lsp.buf.code_action({
						context = { only = { "source.organizeImports" } },
						apply = true,
					})

					-- Give LSP a short moment to apply changes before next step
					vim.defer_fn(callback, 300)
				end

				-- Helper: format buffer (sync)
				local function format_buffer(callback)
					vim.lsp.buf.format({
						bufnr = bufnr,
						async = false, -- blocking ensures no overlap
					})
					callback()
				end

				-- Step 1 → organize imports
				-- Step 2 → format buffer
				-- Step 3 → save buffer
				organize_imports(function()
					format_buffer(function()
						vim.cmd("write")
					end)
				end)
			end

			-- Keymaps --
			vim.keymap.set("n", "K", function()
				vim.lsp.buf.hover({ border = "rounded" })
			end, { desc = "Show hover documentation" })
			vim.keymap.set("i", "<C-k>", function()
				vim.lsp.buf.signature_help({ border = "rounded" })
			end, { desc = "Show function signature help" })
			vim.keymap.set("n", "gd", vim.lsp.buf.definition, { desc = "Go to definition" })
			vim.keymap.set("n", "<leader>ca", vim.lsp.buf.code_action, { desc = "Code action" })
			vim.keymap.set("n", "<leader>fs", format_and_save, { desc = "Organize imports, format, and save document" })
			vim.keymap.set("n", "<leader>E", function()
				vim.diagnostic.open_float(nil, { scope = "buffer" })
			end, { desc = "Show all buffer diagnostics in floating window" })
		end,
	},
}
