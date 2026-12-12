import { useState } from "react";

function stripControlChars(value) {
  return String(value || "").replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g, "");
}

function renderInlineCode(text) {
  const safeText = stripControlChars(text);
  const parts = safeText.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("`") && part.endsWith("`")) {
      return <code key={idx}>{part.slice(1, -1)}</code>;
    }
    if (part.startsWith("**") && part.endsWith("**")) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    return part;
  });
}

function RenderedMarkdown({ markdown }) {
  const lines = (markdown || "").split("\n");
  return (
    <div className="rendered-markdown" aria-label="Rendered impact report">
      {lines.map((line, idx) => {
        if (line.startsWith("# ")) {
          return <h2 key={idx}>{renderInlineCode(line.slice(2))}</h2>;
        }
        if (line.startsWith("## ")) {
          return <h3 key={idx}>{renderInlineCode(line.slice(3))}</h3>;
        }
        if (line.startsWith("### ")) {
          return <h4 key={idx}>{renderInlineCode(line.slice(4))}</h4>;
        }
        if (line.startsWith("- ")) {
          return (
            <div key={idx} className="md-bullet">
              &bull; {renderInlineCode(line.slice(2))}
            </div>
          );
        }
        if (!line.trim()) {
          return <div key={idx} className="md-spacer" />;
        }
        return <p key={idx}>{renderInlineCode(line)}</p>;
      })}
    </div>
  );
}

export default function ReportPreview({ markdown, reviewComment }) {
  const [activeMode, setActiveMode] = useState("rendered");
  const [copied, setCopied] = useState(false);

  if (!markdown && !reviewComment) {
    return null;
  }

  const activeText =
    activeMode === "review" && reviewComment ? reviewComment : markdown;

  const handleCopy = async () => {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(activeText);
      }
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  const handleDownload = () => {
    const filename =
      activeMode === "review" ? "reach-review-comment.md" : "reach-impact-report.md";
    const blob = new Blob([activeText], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return (
    <section className="panel">
      <div className="panel-header-row">
        <div>
          <h3>Review Report &amp; Export</h3>
          <p className="muted small-note">
            Repository-relative impact report and PR review comment ready to copy or download.
          </p>
        </div>

        <div className="toolbar-controls">
          <div className="segmented-control" role="group" aria-label="Report display mode">
            <button
              type="button"
              className={`seg-btn ${activeMode === "rendered" ? "seg-active" : ""}`}
              onClick={() => setActiveMode("rendered")}
            >
              Rendered
            </button>
            <button
              type="button"
              className={`seg-btn ${activeMode === "raw" ? "seg-active" : ""}`}
              onClick={() => setActiveMode("raw")}
            >
              Raw Markdown
            </button>
            {reviewComment && (
              <button
                type="button"
                className={`seg-btn ${activeMode === "review" ? "seg-active" : ""}`}
                onClick={() => setActiveMode("review")}
              >
                PR Review Comment
              </button>
            )}
          </div>

          <button type="button" className="btn-secondary" onClick={handleCopy}>
            {copied ? "Copied!" : "Copy"}
          </button>
          <button type="button" className="btn-primary" onClick={handleDownload}>
            Download (.md)
          </button>
        </div>
      </div>

      {activeMode === "rendered" ? (
        <RenderedMarkdown markdown={markdown} />
      ) : (
        <pre className="markdown-preview" aria-label="Generated Markdown impact report">
          {activeText}
        </pre>
      )}
    </section>
  );
}
