---
name: html-report
description: Author or update a lean, reproducible, standalone HTML report or benchmark script. Use whenever creating or modifying evaluation artifacts, technical comparisons, ML benchmark scripts, or data reports meant for browser inspection.
---

Author single-file, 100% offline, reproducible HTML reports and benchmark generation scripts.

Maintain a direct, pragmatic engineering posture. Follow ASD-STE100 (Simplified Technical English): short declarative sentences, active voice, imperative mood, natural human tone, and zero conversational filler.

---

## 1. Absolute Core Invariants

### A. Artifact Topology & Offline Guarantee

- **Single File on Disk:** Exactly one standalone `.html` file is produced. Never output companion `.png`, `.svg`, `.md`, or `.css` files alongside the report.
- **100% Offline (Air-Gapped):** Zero external runtime network requests. Never link to public CDNs for JavaScript, CSS, or web fonts (no `cdn.plot.ly`, no `cdnjs.cloudflare.com`, no Google Fonts).
- **Zero Script Bloat:** The report generation script must be self-contained. Copy the HTML shell template directly into the script as a Python string constant. Never hardcode absolute or relative paths referencing `~/.dotfiles` in target repository code.

### B. Canonical Dependency Stack

- **`plotly` (Interactive Visualizations):** Emit self-contained charts using `fig.to_html(full_html=False, include_plotlyjs=True)`.
- **`latex2mathml` (Mathematical Equations):** Compile LaTeX strings at build-time to browser-native MathML (`<math>...</math>`). Requires zero client-side JavaScript.
- **`markdown` (Narrative Synthesizer):** Parse Markdown text with extensions `["tables", "fenced_code", "md_in_html"]`.

### C. Safe Injection Pattern (Parser Protection)

Never pass raw `<script>` tags (Plotly) or complex MathML XML through `markdown.markdown()`. The Markdown parser will mangle XML entities (e.g. `&#x003B8;` into `&amp;#x003B8;`) or inject unwanted `<p>` wrapper tags.

- Place exact uppercase tokens in the Markdown source: `CHART_PLACEHOLDER`, `MATH_THETA_PLACEHOLDER`, `MATH_R2_PLACEHOLDER`.
- Compile Markdown to HTML first: `body_html = markdown.markdown(md_content, extensions=...)`.
- Perform exact string replacements _after_ Markdown compilation:
  ```python
  body_html = (
      body_html.replace('<div id="chart-placeholder">CHART_PLACEHOLDER</div>', chart_html)
      .replace("<p>MATH_THETA_PLACEHOLDER</p>", math_theta_html)
      .replace("MATH_THETA_PLACEHOLDER", math_theta_html)
  )
  ```

---

## 2. Python Script Architecture & Reproducibility Standard

Every report generator script (e.g. `scripts/evaluate_<topic>.py`) must follow this canonical structure:

### 1. Header & Docstring

Provide a structured top-of-file docstring stating the script's purpose, dataset scope, evaluated models or techniques, and exact shell execution commands:

```python
#!/usr/bin/env python3
"""
Evaluate <Topic> for <Project>.

Compares <Option A> vs. <Option B> across <Dataset Scope>:
  - Option 1: <Description>
  - Option 2: <Description>

Generates a single, self-contained HTML report into the target output directory.

Usage:
  uv run python scripts/evaluate_<topic>.py
  uv run python scripts/evaluate_<topic>.py --dry-run
  uv run python scripts/evaluate_<topic>.py --output-dir docs/reports
"""
```

### 2. Top-Level Constants (No Magic Numbers)

Define all analysis parameters and simulation hyperparameters at the top of the file as explicit uppercase constants:

```python
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "reports"
TRAIN_YEARS = [2023, 2024]
TEST_YEAR = 2025
RANDOM_SEED = 42
BATCH_SIZE = 16384
```

### 3. Restrained CLI Flags

Limit CLI arguments to operational necessities only. Avoid parameter flag sprawl:

```python
parser = argparse.ArgumentParser(description="Evaluate <Topic> for <Project>")
parser.add_argument("--dry-run", action="store_true", help="Print query scan cost without executing.")
parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Directory for the HTML report.")
args = parser.parse_args()
```

### 4. Deterministic Execution Discipline

Ensure 100% bit-for-bit reproducibility across runs:

1. **Sort Ingested Data Immediately:** BigQuery `GROUP BY` returns rows in non-deterministic shard order. Sort the DataFrame immediately upon fetch before computing any statistics, groupings, or tensor indices:
   ```python
   df = fetch_data(client)
   df = df.sort_values(["list_date", "item_type"]).reset_index(drop=True)
   ```
2. **Single-Threaded Simulation:** Eliminate multi-threaded BLAS/MKL floating-point reduction drift:
   ```python
   torch.set_num_threads(1)
   torch.manual_seed(RANDOM_SEED)
   np.random.seed(RANDOM_SEED)
   random.seed(RANDOM_SEED)
   ```
3. **Isolated Batch Shuffling:** Pass an explicit generator to shuffling operations so models don't fall out of lockstep:
   ```python
   g = torch.Generator().manual_seed(RANDOM_SEED)
   perm = torch.randperm(n, generator=g)
   ```

---

## 3. The 5-Domain CSS & Shell Template

When creating a report generator, copy the verified template from `~/dotfiles/agents/skills/html-report/template.html` directly into the script.

In Python, define it as `HTML_SHELL_TEMPLATE = """..."""` and **double all CSS curly braces (`{{` and `}}`)** so Python's `.format(title=..., body=...)` succeeds without KeyError exceptions.

### Unified Design System Tokens

- **Background:** `#0d1117` (Dark slate canvas)
- **Cards & Surfaces:** `#161b22` (Elevated containers, table headers, code blocks)
- **Borders & Dividers:** `1px solid #30363d` (Applied universally with `border-radius: 6px`)
- **Primary Text:** `#c9d1d9` (High contrast, readable slate)
- **Headings & Bold Text:** `#ffffff` (Crisp white)
- **Clickable Targets & Summaries:** `#58a6ff` (GitHub blue)

### The 5 CSS Domains

1. **Typography & Document Canvas:** `body` (max-width `960px`, line-height `1.55`), `h1`–`h3`, `hr`.
2. **Inline & Block Code:** `code` (monospace pill), `pre` (scrollable container), `pre code` (reset inner background and padding).
3. **Structured Data & Media (Tables, Images):**
   - Tables must use `border-collapse: separate; border-spacing: 0; border: 1px solid #30363d; border-radius: 6px; overflow: hidden;` to enable curved corners.
   - `th, td` use `border-bottom` and `border-right`, with `:last-child` overrides to eliminate double outer borders.
   - Images must have `max-width: 100%; border: 1px solid #30363d; border-radius: 6px; display: block;`.
4. **Interactive Accordions:** `details` (inherits transparent background, borders match surfaces), `summary` (`cursor: pointer; color: #58a6ff; font-weight: 600;`).
5. **Mathematical Notation:** `.math-block` (centered card, `overflow-x: auto`), `math` (`font-size: 19px; color: #c9d1d9;`).

---

## 4. Mathematics & Equation Standard (`latex2mathml`)

### Implementation Pattern

```python
import latex2mathml.converter

def render_math_block(latex_str: str) -> str:
    """Compile LaTeX to native browser MathML wrapped in a centered card."""
    mathml = latex2mathml.converter.convert(latex_str)
    return f'<div class="math-block">{mathml}</div>'
```

### Critical LaTeX Syntax Rules for `latex2mathml`

- **Do NOT escape underscores inside `\text{}`:**
  - `\text{days_in_year}` -> Renders cleanly as `days_in_year`.
  - `\text{days\_in\_year}` -> Incorrectly renders literal backslash: `days\_in\_year`.
- **Use `\Big|` or `\implies` with spacing:**
  - `r"\theta = \frac{2\pi \cdot (\text{doy} - 0.5)}{\text{days_in_year}} \quad \Big| \quad \text{doy_sin} = \sin(\theta), \quad \text{doy_cos} = \cos(\theta)"`
- **Fractions & Summations:**
  - `r"\text{Seasonal } R^2 = 1 - \frac{\sum w_i (P_i - \hat{P}_i)^2}{\sum w_i (P_i - \bar{P})^2}"`

---

## 5. Visualizations & Media Standard

### A. Interactive Charts (Plotly)

- Always use `plotly_dark` theme with colors matching the report canvas:
  ```python
  fig.update_layout(
      template="plotly_dark",
      paper_bgcolor="#0d1117",
      plot_bgcolor="#161b22",
      font={"color": "#c9d1d9", "size": 12},
      hovermode="x unified",
      margin={"l": 60, "r": 20, "t": 80, "b": 40},
  )
  ```
- Lock stacked subplots to a shared vertical scale where appropriate (`matches="y"`, `range=[ymin, ymax]`).
- Export as standalone HTML: `fig.to_html(full_html=False, include_plotlyjs=True)`.

### B. Static Diagrams & Confusion Matrices (Base64 Inlining)

If embedding static PNG diagrams, confusion matrices, or photos, embed them directly as Data URIs:

```python
import base64

def inline_image(path_or_bytes: Path | bytes, mime: str = "image/png") -> str:
    """Embed local image as an offline Base64 Data URI."""
    data = path_or_bytes if isinstance(path_or_bytes, bytes) else path_or_bytes.read_bytes()
    b64 = base64.b64encode(data).decode("utf-8")
    return f'<img src="data:{mime};base64,{b64}" alt="Report Visual">'
```

---

## 6. Tone, Editorial Style & Accessibility

Maintain an honest, transparent, and grounded engineering tone. Write like a human engineer explaining results to colleagues:

1. **Zero Obfuscation & See-Through Methodology:**
   - Clearly describe what the models take as input, what they predict, what they were trained on, and how ground truth was measured.
   - Disclose sample sizes, scan costs, and any limitations or negative metric values honestly.
2. **Accessible Physical Explanations:**
   - Never assume the reader remembers specific domain or warehouse mechanics. Explain real-world physical drivers clearly and concisely.
   - _Example:_ Explain why coats peak in winter and jeans remain flat, or how 10-day automated markdown schedules impact observed prices.
3. **Structured Metric Reading Guides:**
   - Always include an intuitive reading guide for complex mathematical metrics:
     - What does positive % mean?
     - What does 0.0% represent? (The baseline of predicting a flat line).
     - What does negative % indicate? (Fitting random noise on low sample counts).
4. **Style Restrictions:**
   - **Zero Emojis:** Do not use rocket ships, checkmarks, or warning emojis.
   - **Zero Em-Dashes:** Use standard parentheses or clean declarative sentences.
   - **Zero Prose Bullet Prefixes:** Do not begin normal prose sentences with a dash (`-`). Use standard paragraphs or formatted bold bullets (`* **Key:** Explanation`).
5. **Accordions for Deep-Dives (`<details>`):**
   - Keep the main narrative focused and punchy.
   - Tuck data extraction schemas, regression equations, overnight cliff boundary tables, and calendar edge-case tables inside collapsible `<details>` blocks.
   - Ensure a blank line precedes every Markdown bullet list inside `<details markdown="1">` so Python-Markdown does not collapse them into inline text.
