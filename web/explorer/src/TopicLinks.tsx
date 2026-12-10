import type { OpenTopic, Topic } from "./api";

type TopicLinksProps = {
  topics: Topic[];
  openTopic: OpenTopic;
};

export function TopicLinks({ topics, openTopic }: TopicLinksProps) {
  return <div className="scope-row">
    {topics.map(({ id, name }) =>
      <button type="button" className="topic-chip" key={id} onClick={() => openTopic(id)}>{name}</button>)}
  </div>;
}
