import type { ReactNode } from 'react';
import { MarkdownText } from '../MarkdownText';

type ChatBubbleProps = {
  role: 'user' | 'assistant';
  children: ReactNode;
};

export function ChatBubble({ role, children }: ChatBubbleProps) {
  return (
    <div className={`flex w-full ${role === 'user' ? 'justify-end' : 'justify-start'}`}>
      <div className={`p-3 rounded max-w-[85%] border text-xs break-words leading-relaxed ${
        role === 'user' 
          ? 'bg-primary border-primary text-white' 
          : 'bg-white border-slate-200 text-text'
      }`}>
        {typeof children === 'string' ? (
          <MarkdownText text={children} />
        ) : (
          children
        )}
      </div>
    </div>
  );
}
