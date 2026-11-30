import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize';
import type { Options as SanitizeSchema } from 'rehype-sanitize';
import 'katex/dist/katex.min.css';
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter';
import { oneLight } from 'react-syntax-highlighter/dist/esm/styles/prism';

/**
 * Minimal schema extending the default to allow remark-math intermediary
 * nodes through sanitization.
 *
 * Plugin order: rehypeSanitize → rehypeKatex.
 * At sanitize-time the HAST tree contains temporary <span class="math-inline">
 * and <div class="math-display"> placeholders (inserted by remark-math).
 * These must survive sanitization so that rehype-katex can later replace them
 * with full KaTeX rendering.
 *
 * We do NOT need to allow MathML, style, aria, or KaTeX-specific class names
 * in the schema—rehype-katex runs *after* sanitization, so its output is
 * untouched by the filter.
 */
function buildMathAwareSchema(): SanitizeSchema {
  const schema = structuredClone(defaultSchema);

  // Allow remark-math placeholders for inline and display math.
  // Pattern /^math-/ matches "math-inline" and "math-display".
  schema.attributes!.span = [
    ...(schema.attributes!.span ?? []),
    ['className', /^math-/],
  ];
  schema.attributes!.div = [
    ...(schema.attributes!.div ?? []),
    ['className', /^math-/],
  ];

  return schema;
}

const mathAwareSchema = buildMathAwareSchema();

interface MarkdownTextProps {
  text: string;
}

export function MarkdownText({ text }: MarkdownTextProps) {
  if (!text) return null;

  return (
    <div className="markdown-body">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        // order: sanitize intermediary HAST → render KaTeX from math placeholders
        rehypePlugins={[[rehypeSanitize, mathAwareSchema], rehypeKatex]}
        components={{
          code(props) {
            const { children, className, node, ref, ...rest } = props;
            void node;
            void ref;
            const match = /language-(\w+)/.exec(className || '');
            return match ? (
              <SyntaxHighlighter
                className="code-block-wrapper"
                customStyle={{
                  background: '#f8fafc',
                  color: '#334155',
                  fontSize: '0.85rem',
                  lineHeight: 1.7,
                  margin: '12px 0',
                  padding: '14px 16px',
                  border: '1px solid #e2e8f0',
                  borderRadius: '8px',
                }}
                PreTag="div"
                language={match[1]}
                // eslint-disable-next-line @typescript-eslint/no-explicit-any
                style={oneLight as any}
                {...rest}
              >
                {String(children).replace(/\n$/, '')}
              </SyntaxHighlighter>
            ) : (
              <code className={`${className || ''} inline-code`} {...rest}>
                {children}
              </code>
            );
          },
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
