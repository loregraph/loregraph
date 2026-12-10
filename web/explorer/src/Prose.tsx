import Markdown from "react-markdown";

export function Prose({ text }: { text: string }) {
  return <div className="prose">
    <Markdown disallowedElements={["img"]}>{text}</Markdown>
  </div>;
}

export function PreviewText({ text }: { text: string }) {
  return <span className="preview-text">
    <Markdown allowedElements={["code"]} unwrapDisallowed>
      {text.trim().replace(/\s+/g, " ")}
    </Markdown>
  </span>;
}
