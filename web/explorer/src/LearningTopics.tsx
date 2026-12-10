import { useState, type FormEvent } from "react";
import { api, type OpenTopic, type Topic, type TopicAssignment } from "./api";
import { TopicLinks } from "./TopicLinks";

type LearningTopicsProps = {
  learningId: string;
  assigned: Topic[];
  available: Topic[];
  openTopic: OpenTopic;
  refresh: () => void;
};

export function LearningTopics({ learningId, assigned, available, openTopic, refresh }: LearningTopicsProps) {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save(event: FormEvent<HTMLFormElement>) {
    // Keep the current learning visible if another editor has changed its topics.
    event.preventDefault();
    if (saving) return;
    const assignment: TopicAssignment = {
      expected_topic_names: assigned.map(({ name }) => name),
      topic_names: new FormData(event.currentTarget).getAll("topic").map(String),
    };
    setSaving(true);
    setError("");
    try {
      await api<Topic[]>(`/learnings/${encodeURIComponent(learningId)}/topics`, undefined, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(assignment),
      });
      setEditing(false);
      refresh();
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not save topics.");
    } finally {
      setSaving(false);
    }
  }

  if (!available.length && !assigned.length) return null;

  return <section className="rule-field learning-topics" aria-labelledby="learning-topics-title">
    <div className="section-heading">
      <h4 id="learning-topics-title">Topics</h4>
      {!editing && available.length > 0 &&
        <button className="text-button" onClick={() => setEditing(true)}>Edit topics</button>}
    </div>
    {assigned.length > 0 && <TopicLinks topics={assigned} openTopic={openTopic} />}
    {editing && <form className="editor" onSubmit={save}>
      <div className="topic-options">
        {available.map(({ id, name, description }) => <label key={id} className="graph-toggle">
          <input type="checkbox" name="topic" value={name} disabled={saving}
            defaultChecked={assigned.some((topic) => topic.id === id)} />
          <span title={description ?? undefined}>{name}</span>
        </label>)}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="actions-row">
        <button className="primary" aria-busy={saving} aria-disabled={saving}>{saving ? "Saving..." : "Save topics"}</button>
        <button type="button" disabled={saving} onClick={() => { setEditing(false); setError(""); }}>Cancel</button>
      </div>
    </form>}
  </section>;
}
