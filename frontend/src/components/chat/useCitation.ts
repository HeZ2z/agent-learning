import { useState, useCallback } from 'react';

import type { CitationTarget } from './InlineCitations';

type UseCitationOptions = {
  activeMaterialId: string | null;
  onSwitchMaterial?: (materialId: string, segmentIndex: number) => void;
};

type UseCitationReturn = {
  highlightedSegmentIndex: number | null;
  clearHighlight: () => void;
  handleCitationClick: (target: CitationTarget) => void;
};

export function useCitation({
  activeMaterialId,
  onSwitchMaterial,
}: UseCitationOptions): UseCitationReturn {
  const [highlightedSegmentIndex, setHighlightedSegmentIndex] = useState<number | null>(null);

  const clearHighlight = useCallback(() => {
    setHighlightedSegmentIndex(null);
  }, []);

  const handleCitationClick = useCallback(
    (target: CitationTarget) => {
      if (target.kind !== 'material_segment') return;

      const { materialId, segmentIndex } = target;

      if (materialId === activeMaterialId) {
        setHighlightedSegmentIndex(segmentIndex);
      } else if (onSwitchMaterial) {
        onSwitchMaterial(materialId, segmentIndex);
      }
    },
    [activeMaterialId, onSwitchMaterial],
  );

  return { highlightedSegmentIndex, clearHighlight, handleCitationClick };
}
