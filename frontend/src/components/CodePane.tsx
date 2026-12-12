import React, { useEffect, useRef } from "react";

interface CodePaneProps {
  title: string;
  subtitle?: string;
  code: string;
  highlightRange?: [number, number] | null;
  highlightColor?: "gold" | "sage" | "crimson";
  badgeText?: string;
  emptyMessage?: string;
}

export const CodePane: React.FC<CodePaneProps> = ({
  title,
  subtitle,
  code,
  highlightRange,
  highlightColor = "gold",
  badgeText,
  emptyMessage = "No source loaded.",
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const lines = code ? code.split(/\r?\n/) : [];

  useEffect(() => {
    if (!highlightRange || highlightRange[0] <= 0 || !containerRef.current) return;
    const container = containerRef.current;
    const target = container.querySelector<HTMLElement>(
      `[data-line="${highlightRange[0]}"]`
    );
    if (target) {
      const targetTop = target.offsetTop - container.offsetTop;
      container.scrollTo({
        top: Math.max(0, targetTop - container.clientHeight / 2),
        behavior: "smooth",
      });
    }
  }, [highlightRange]);

  const highlightBg =
    highlightColor === "sage"
      ? "bg-[#2D7A4D]/15 border-l-2 border-[#2D7A4D]"
      : highlightColor === "crimson"
      ? "bg-[#C92A2A]/15 border-l-2 border-[#C92A2A]"
      : "bg-[#B87B1E]/15 border-l-2 border-[#B87B1E]";

  return (
    <div className="flex flex-col rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] overflow-hidden h-[560px]">
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#E5DDD0] bg-[#F3ECE1]">
        <div>
          <div className="text-sm font-semibold text-[#1F1A17] tracking-tight">{title}</div>
          {subtitle && <div className="text-xs text-[#6B5E52]">{subtitle}</div>}
        </div>
        {badgeText && (
          <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[#EDE4D6] text-[#B87B1E] border border-[#B87B1E]/30">
            {badgeText}
          </span>
        )}
      </div>

      <div ref={containerRef} className="flex-1 overflow-auto font-mono text-xs leading-5 py-2">
        {lines.length === 0 ? (
          <div className="p-6 text-center text-[#8C7D6E]">{emptyMessage}</div>
        ) : (
          lines.map((lineText, idx) => {
            const lineNo = idx + 1;
            const isHighlighted =
              highlightRange &&
              highlightRange[0] > 0 &&
              lineNo >= highlightRange[0] &&
              lineNo <= highlightRange[1];
            const hasRuleTag = /@rule\s+R-?\d+/i.test(lineText);

            return (
              <div
                key={lineNo}
                data-line={lineNo}
                className={`flex px-3 py-0.5 transition-colors ${
                  isHighlighted
                    ? highlightBg
                    : hasRuleTag
                    ? "bg-[#B87B1E]/5"
                    : "hover:bg-[#F3ECE1]/70"
                }`}
              >
                <span className="select-none w-10 shrink-0 text-right pr-3 text-[#9C8D7E]">
                  {lineNo}
                </span>
                <pre className="whitespace-pre text-[#1F1A17] flex-1">
                  {lineText || " "}
                </pre>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
