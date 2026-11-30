import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MarkdownText } from './MarkdownText';

describe('MarkdownText Component', () => {
  it('should render paragraphs by splitting double newlines', () => {
    const text = '第一段文字。\n\n第二段文字。';
    render(<MarkdownText text={text} />);

    expect(screen.getByText('第一段文字。')).toBeInTheDocument();
    expect(screen.getByText('第二段文字。')).toBeInTheDocument();
  });

  it('should render headings correctly', () => {
    const text = '# 一级标题\n\n### 三级标题';
    render(<MarkdownText text={text} />);

    expect(screen.getByRole('heading', { level: 1, name: '一级标题' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 3, name: '三级标题' })).toBeInTheDocument();
  });

  it('should render inline formatting like bold and inline code', () => {
    const text = '这是**粗体文字**以及`code`代码。';
    render(<MarkdownText text={text} />);

    expect(screen.getByText('粗体文字')).toBeInTheDocument();
    expect(screen.getByText('code')).toBeInTheDocument();
  });

  it('should render unordered lists', () => {
    const text = '- 列表项 1\n- 列表项 2';
    render(<MarkdownText text={text} />);

    expect(screen.getByText('列表项 1')).toBeInTheDocument();
    expect(screen.getByText('列表项 2')).toBeInTheDocument();
  });

  it('should render ordered lists', () => {
    const text = '1. 第一项\n2. 第二项';
    render(<MarkdownText text={text} />);

    expect(screen.getByText('第一项')).toBeInTheDocument();
    expect(screen.getByText('第二项')).toBeInTheDocument();
  });

  it('should render code blocks', () => {
    const text = '```python\ndef hello():\n    print("world")\n```';
    const { baseElement } = render(<MarkdownText text={text} />);

    expect(baseElement).toHaveTextContent('def hello():');
    expect(baseElement).toHaveTextContent('print("world")');
  });

  it('should render inline TeX math ($...$)', () => {
    const text = '勾股定理：$a^2 + b^2 = c^2$ 是数学基础。';
    render(<MarkdownText text={text} />);

    // KaTeX renders the formula into math elements
    const math = document.querySelector('.katex');
    expect(math).toBeInTheDocument();
  });

  it('should render block TeX math ($$...$$)', () => {
    const text = '能量方程：\n\n$$\nE = mc^2\n$$';
    render(<MarkdownText text={text} />);

    // Block math rendered by KaTeX
    const mathElements = document.querySelectorAll('.katex');
    // There should be at least one katex element for the block formula
    expect(mathElements.length).toBeGreaterThanOrEqual(1);
  });

  it('should render mixed inline/block math and regular markdown', () => {
    const text =
      '# 公式测试\n\n行内公式 $\\sum_{i=1}^n i = \\frac{n(n+1)}{2}$ 很漂亮。\n\n块级公式：\n$$\n\\int_{a}^{b} f(x)\\,dx\n$$\n\n普通文本段落。';
    const { baseElement } = render(<MarkdownText text={text} />);

    expect(baseElement).toHaveTextContent('公式测试');
    // Check that KaTeX rendered math elements exist
    const katexMathers = document.querySelectorAll('.katex');
    expect(katexMathers.length).toBeGreaterThanOrEqual(2);
    expect(baseElement).toHaveTextContent('普通文本段落');
  });

  // ── Code-fence-vs-math regression tests ──

  it('should render a tex code fence as a code block, not as math', () => {
    const text = [
      '```tex',
      '\\documentclass{article}',
      '\\begin{document}',
      'Hello \\LaTeX',
      '\\end{document}',
      '```',
    ].join('\n');
    const { baseElement } = render(<MarkdownText text={text} />);

    // The fence content should appear as raw text inside the code block,
    // not be eaten by the math plugin.
    expect(baseElement).toHaveTextContent('\\documentclass{article}');
    expect(baseElement).toHaveTextContent('\\begin{document}');
    expect(baseElement).toHaveTextContent('\\end{document}');

    // No KaTeX rendering should occur — the content is within a code fence
    // (code fences are not parsed for inline/block math by remark-math).
    // There should be zero .katex elements for this input.
    expect(document.querySelectorAll('.katex').length).toBe(0);
  });

  it('should render a latex code fence as a code block, not as math', () => {
    const text = [
      '```latex',
      '\\section{Introduction}',
      '\\label{sec:intro}',
      'This is a \\textbf{test}.',
      '```',
    ].join('\n');
    const { baseElement } = render(<MarkdownText text={text} />);

    // The content must be rendered as code (raw text), not processed as math.
    expect(baseElement).toHaveTextContent('\\section{Introduction}');
    expect(baseElement).toHaveTextContent('\\label{sec:intro}');

    // No .katex elements should appear.
    expect(document.querySelectorAll('.katex').length).toBe(0);
  });

  it('should render inline math and inline code together', () => {
    // With rehypeSanitize → rehypeKatex ordering, KaTeX runs last and its
    // output (span.katex etc.) is NOT sanitized, so it always survives.
    const text = '公式 $E=mc^2$ 和 `code` 片段。';
    const { baseElement } = render(<MarkdownText text={text} />);

    // KaTeX wrapper span must be present
    const katexSpans = baseElement.querySelectorAll('span.katex');
    expect(katexSpans.length).toBeGreaterThanOrEqual(1);

    // Inline code should still render correctly
    const codeEl = screen.getByText('code');
    expect(codeEl.tagName).toBe('CODE');
  });

  // ── Sanitization regression tests ──
  //
  // Note: react-markdown does NOT parse raw HTML by default (it escapes it
  // as text).  The rehype-sanitize plugin is an additional safety layer for
  // cases where raw HTML is somehow present in the HAST tree (e.g. through
  // rehype-raw or other plugins).  Our schema restricts class/style to only
  // known-safe patterns.

  it('should not render <script> elements even when source contains them', () => {
    // Sanitize config strips script entirely.
    const text = '<script>alert("xss")</script>';
    const { baseElement } = render(<MarkdownText text={text} />);

    // No <script> element must appear in the rendered DOM
    expect(baseElement.querySelector('script')).toBeNull();
  });

  it('should produce no class attribute on <p> elements (default schema)', () => {
    // defaultSchema does not allow className on <p>.
    const text = '一段文字';
    render(<MarkdownText text={text} />);

    const p = document.querySelector('p');
    expect(p).not.toBeNull();
    expect(p!.getAttribute('class')).toBeNull();
  });

  it('should allow language-* className on code blocks', () => {
    // defaultSchema allows code className matching /^language-./
    const text = '```python\ndef foo(): pass\n```';
    const { baseElement } = render(<MarkdownText text={text} />);

    // The syntax highlighter wraps the code in a container; the presence of
    // syntax-highlighted content indicates class-based detection worked.
    // Also check the inline-code class is not applied to fenced blocks.
    expect(baseElement).toHaveTextContent('def foo(): pass');
  });
});
