type CitationTarget =
  | { kind: 'unknown'; raw: string }
  | { kind: 'material_segment'; materialId: string; segmentIndex: number; raw: string }
  | { kind: 'plain_label'; label: string; raw: string };

type Citation = {
  number: number;
  target: CitationTarget;
};

function parseCitationRef(raw: string): CitationTarget {
  // single segment: material:{id}:segment:{index}
  const singleMatch = raw.match(/^material:([a-zA-Z0-9_-]+):segment:(\d+)$/);
  if (singleMatch) {
    return {
      kind: 'material_segment',
      materialId: singleMatch[1],
      segmentIndex: Number(singleMatch[2]),
      raw,
    };
  }

  // multi segment: material:{id}:segments:{index1,index2,...}
  const multiMatch = raw.match(/^material:([a-zA-Z0-9_-]+):segments:(\d+(?:,\d+)*)$/);
  if (multiMatch) {
    const firstIndex = Number(multiMatch[2].split(',')[0]);
    return {
      kind: 'material_segment',
      materialId: multiMatch[1],
      segmentIndex: firstIndex,
      raw,
    };
  }

  const plainLabel = raw.replace(/^material:/, '').trim();
  if (plainLabel) {
    return { kind: 'plain_label', label: plainLabel, raw };
  }

  return { kind: 'unknown', raw };
}

function buildCitations(sourceRefs: string[]): Citation[] {
  return sourceRefs.map((ref, i) => ({
    number: i + 1,
    target: parseCitationRef(ref),
  }));
}

type InlineCitesProps = {
  sourceRefs: string[];
  onCitationClick: (target: CitationTarget) => void;
};

export function InlineCites({ sourceRefs, onCitationClick }: InlineCitesProps) {
  if (sourceRefs.length === 0) return null;

  const citations = buildCitations(sourceRefs);

  return (
    <>
      {citations.map((citation) => (
        <sup key={citation.number}>
          <button
            type="button"
            className="inline cursor-pointer border-0 bg-transparent p-0 align-super text-xs font-semibold leading-none text-primary hover:underline"
            onClick={() => onCitationClick(citation.target)}
            title={
              citation.target.kind === 'material_segment'
                ? `跳转到材料 segment ${citation.target.segmentIndex}`
                : citation.target.kind === 'plain_label'
                  ? citation.target.label
                  : citation.target.raw
            }
          >
            [{citation.number}]
          </button>
        </sup>
      ))}
    </>
  );
}

type CitationFootnotesProps = {
  sourceRefs: string[];
  onCitationClick: (target: CitationTarget) => void;
};

export function CitationFootnotes({ sourceRefs, onCitationClick }: CitationFootnotesProps) {
  if (sourceRefs.length === 0) return null;

  const citations = buildCitations(sourceRefs);

  return (
    <div className="mt-2 flex flex-col gap-1 border-t border-slate-200 pt-2">
      {citations.map((citation) => (
        <button
          key={citation.number}
          type="button"
          className="inline-flex cursor-pointer items-baseline gap-1 border-0 bg-transparent p-0 text-left text-xs text-slate-500 transition-colors hover:text-primary"
          onClick={() => onCitationClick(citation.target)}
          title={
            citation.target.kind === 'material_segment'
              ? `跳转到材料 segment ${citation.target.segmentIndex}`
              : citation.target.kind === 'plain_label'
                ? citation.target.label
                : citation.target.raw
          }
        >
          <span className="shrink-0 font-semibold text-primary">[{citation.number}]</span>
          <span className="break-all leading-snug">
            {citation.target.kind === 'material_segment'
              ? `材料 segment ${citation.target.segmentIndex}`
              : citation.target.kind === 'plain_label'
                ? citation.target.label
                : citation.target.raw}
          </span>
        </button>
      ))}
    </div>
  );
}

export type { CitationTarget };
