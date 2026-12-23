// Generated from FastAPI. Run npm run types:generate to update.
export interface paths {
    "/api/explorer/learnings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Learning List */
        get: operations["learning_list_api_explorer_learnings_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/learnings/{identifier}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Learning Detail */
        get: operations["learning_detail_api_explorer_learnings__identifier__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/topics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Topics */
        get: operations["topics_api_explorer_topics_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/learnings/{identifier}/topics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Assign Topics */
        put: operations["assign_topics_api_explorer_learnings__identifier__topics_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/actors": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Actors */
        get: operations["actors_api_explorer_actors_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/modules": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Modules */
        get: operations["modules_api_explorer_modules_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/graph/network": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Network */
        get: operations["network_api_explorer_graph_network_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/graph/query": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cypher */
        post: operations["cypher_api_explorer_graph_query_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/graph": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Graph */
        get: operations["graph_api_explorer_graph_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/reviews": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Pending */
        get: operations["pending_api_explorer_reviews_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/history": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** History */
        get: operations["history_api_explorer_history_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/proposals/{identifier}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Proposal */
        get: operations["proposal_api_explorer_proposals__identifier__get"];
        /** Edit Proposal */
        put: operations["edit_proposal_api_explorer_proposals__identifier__put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/consolidations/{identifier}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Consolidation */
        get: operations["consolidation_api_explorer_consolidations__identifier__get"];
        /** Edit Consolidation */
        put: operations["edit_consolidation_api_explorer_consolidations__identifier__put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/proposals/{identifier}/decision": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Review Proposal */
        post: operations["review_proposal_api_explorer_proposals__identifier__decision_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/explorer/consolidations/{identifier}/decision": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Review Consolidation */
        post: operations["review_consolidation_api_explorer_consolidations__identifier__decision_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Me */
        get: operations["me_api_me_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** Actor */
        Actor: {
            /**
             * Id
             * Format: uuid
             * @description Stable actor ID within this repository.
             */
            id: string;
            /** @description How LoreGraph identifies this contributor. */
            kind: components["schemas"]["ActorKind"];
            /**
             * Name
             * @description Display name of the contributor or service.
             */
            name: string;
        };
        /**
         * ActorKind
         * @enum {string}
         */
        ActorKind: "local" | "verified_person" | "service";
        /**
         * Audience
         * @enum {string}
         */
        Audience: "shared" | "personal";
        /** Consolidation */
        Consolidation: {
            /**
             * Id
             * Format: uuid
             * @description Consolidation ID.
             */
            id: string;
            /**
             * Proposed By
             * @description Service that generated this decision, when known.
             */
            proposed_by?: string | null;
            /**
             * Edited By
             * @description Actor who last edited this decision, when known.
             */
            edited_by?: string | null;
            /**
             * Reviewed By
             * @description Actor who accepted or dismissed the decision, when known.
             */
            reviewed_by?: string | null;
            /**
             * Inputs
             * @description The two pinned revisions being compared.
             */
            inputs: [
                components["schemas"]["LearningRef"],
                components["schemas"]["LearningRef"]
            ];
            /**
             * Inputs Current
             * @description Whether both pinned revisions are still in recall.
             * @default true
             */
            inputs_current: boolean;
            /** @description Comparison progress. */
            status: components["schemas"]["JobStatus"];
            /**
             * Attempts
             * @description Number of times a worker has claimed it.
             */
            attempts: number;
            /**
             * Version
             * @description Increases with each edit or review; send it as expected_version.
             */
            version: number;
            /**
             * Prompt Version
             * @description Version of the comparison instructions used.
             * @default 1
             */
            prompt_version: number;
            /**
             * Created At
             * Format: date-time
             * @description When the pair was queued.
             */
            created_at: string;
            /**
             * Updated At
             * Format: date-time
             * @description When the comparison last changed.
             */
            updated_at: string;
            /**
             * Lease Until
             * @description When the current worker's claim expires.
             */
            lease_until?: string | null;
            /**
             * Error
             * @description Most recent failure.
             */
            error?: string | null;
            /** @description Current decision, including reviewer edits. */
            decision?: components["schemas"]["ConsolidationDecision"] | null;
            /** @description The decision as first produced. */
            original_decision?: components["schemas"]["ConsolidationDecision"] | null;
            /** @description Review state; null until a decision needs review and for automatic keep decisions. */
            review_status?: components["schemas"]["ReviewStatus"] | null;
            /**
             * Review Reason
             * @description Reason given when it was accepted or dismissed.
             */
            review_reason?: string | null;
            /**
             * Sources
             * @description Both input revisions with their guidance and evidence.
             */
            sources?: components["schemas"]["SynthesisLearning"][];
        };
        /**
         * ConsolidationAction
         * @enum {string}
         */
        ConsolidationAction: "keep" | "retire" | "merge" | "exception" | "supersede" | "conflict";
        /** ConsolidationDecision */
        ConsolidationDecision: {
            /** @description keep both rules; retire inputs that only record one-off requirements; merge them; make one an exception to the other; supersede one with the other; or flag a conflict. */
            action: components["schemas"]["ConsolidationAction"];
            /**
             * Reason
             * @description What the evidence decided and why this action follows.
             */
            reason: string;
            /** @description Input revision that receives the new content, for merge, exception, and supersede; null otherwise. */
            target?: components["schemas"]["LearningRef"] | null;
            /**
             * Retire Targets
             * @description Input revisions to retire, for retire; empty otherwise.
             * @default []
             */
            retire_targets: components["schemas"]["LearningRef"][];
            /** @description Complete new guidance for the target, for merge, exception, and supersede; null otherwise. */
            content?: components["schemas"]["GuidanceContent"] | null;
            /**
             * Citations
             * @description Evidence for the new content, each with a verbatim quote; empty when there is no new content.
             * @default []
             */
            citations: components["schemas"]["EvidenceReference"][];
        };
        /** ConsolidationEdit */
        ConsolidationEdit: {
            /**
             * Expected Version
             * @description Consolidation version you inspected. The edit fails if it changed.
             */
            expected_version: number;
            /** @description Complete replacement decision. */
            decision: components["schemas"]["ConsolidationDecision"];
        };
        /** ConsolidationHistoryPage */
        ConsolidationHistoryPage: {
            /** Pairs */
            pairs: components["schemas"]["ConsolidationHistoryPair"][];
            /** Previous Offset */
            previous_offset: number | null;
            /** Next Offset */
            next_offset: number | null;
        };
        /** ConsolidationHistoryPair */
        ConsolidationHistoryPair: {
            latest: components["schemas"]["ConsolidationSummary"];
            /** Earlier */
            earlier: components["schemas"]["ConsolidationSummary"][];
        };
        /** ConsolidationSummary */
        ConsolidationSummary: {
            /**
             * Id
             * Format: uuid
             * @description Consolidation ID.
             */
            id: string;
            /** @description automatic_keep when the model kept both rules; otherwise the reviewer's decision. */
            outcome: components["schemas"]["HistoryOutcome"];
            /**
             * Updated At
             * Format: date-time
             * @description When the decision was final.
             */
            updated_at: string;
            /**
             * Inputs
             * @description The two compared revisions.
             */
            inputs: [
                components["schemas"]["LearningRef"],
                components["schemas"]["LearningRef"]
            ];
            /**
             * Rules
             * @description Shortened guidance of each input, in the same order.
             */
            rules: [
                string,
                string
            ];
        };
        /**
         * CreatorFilter
         * @enum {string}
         */
        CreatorFilter: "unknown";
        /**
         * Derivation
         * @enum {string}
         */
        Derivation: "explicit" | "inferred";
        /** Evidence */
        Evidence: {
            /**
             * Source Id
             * @description Stable ID for this exact excerpt. Reuse it only to retry an identical submission.
             */
            source_id: string;
            /**
             * Text
             * @description Original feedback, preserved exactly.
             */
            text: string;
            /**
             * Files
             * @description Files the feedback referred to. This records where it came from; it does not set the guidance scope.
             * @default []
             */
            files: string[];
            /**
             * Context
             * @description Earlier messages that show what the feedback corrected.
             * @default []
             */
            context: components["schemas"]["EvidenceContext"][];
            /**
             * Id
             * Format: uuid
             * @description Database ID of the evidence.
             */
            id: string;
            /**
             * Created At
             * Format: date-time
             * @description When the evidence was first saved.
             */
            created_at: string;
            /**
             * Submitted By
             * @description Actor who first recorded this source, when known.
             */
            submitted_by?: string | null;
        };
        /** EvidenceCitation */
        EvidenceCitation: {
            /** @description The cited evidence. */
            evidence: components["schemas"]["Evidence"];
            /**
             * Quote
             * @description Verbatim passage cited from the evidence.
             */
            quote: string;
            /**
             * @description Whether the source supports or challenges the revision.
             * @default supports
             */
            stance: components["schemas"]["EvidenceStance"];
        };
        /** EvidenceContext */
        EvidenceContext: {
            /**
             * Source Id
             * @description Stable ID of this message.
             */
            source_id: string;
            /** @description Who wrote the message. Assistant messages explain context; they are not user decisions. */
            role: components["schemas"]["MessageRole"];
            /**
             * Text
             * @description The message text, preserved exactly.
             */
            text: string;
        };
        /** EvidenceReference */
        EvidenceReference: {
            /**
             * Source Id
             * @description Source ID of saved evidence.
             */
            source_id: string;
            /**
             * Quote
             * @description Passage that occurs verbatim in that evidence.
             */
            quote: string;
            /**
             * @description Whether the source supports or challenges the guidance.
             * @default supports
             */
            stance: components["schemas"]["EvidenceStance"];
        };
        /**
         * EvidenceStance
         * @enum {string}
         */
        EvidenceStance: "supports" | "challenges";
        /** GraphEdge */
        GraphEdge: {
            /**
             * Source
             * @description Source node key, in kind/id form.
             */
            source: string;
            /**
             * Target
             * @description Target node key, in kind/id form.
             */
            target: string;
            relation: components["schemas"]["GraphRelationship"];
        };
        /** GraphNeighbor */
        GraphNeighbor: {
            node: components["schemas"]["GraphNode"];
            relation: components["schemas"]["GraphRelationship"];
            /** Incoming */
            incoming: boolean;
        };
        /** GraphNetwork */
        GraphNetwork: {
            /** Nodes */
            nodes: components["schemas"]["GraphNode"][];
            /** Relationships */
            relationships: components["schemas"]["GraphEdge"][];
        };
        /** GraphNode */
        GraphNode: {
            /** Id */
            id: string;
            kind: components["schemas"]["NodeKind"];
            /** Label */
            label: string;
            ref?: components["schemas"]["LearningRef"] | null;
        };
        /** GraphNodeDetails */
        GraphNodeDetails: {
            /**
             * Attributed To
             * @description Actor who saved the revision or submitted the evidence.
             */
            attributed_to: string | null;
            /**
             * Tags
             * @description Scope tags on this revision, file, or module.
             */
            tags: components["schemas"]["ScopeTag"][];
            /**
             * Topics
             * @description Topics assigned to the learning.
             */
            topics: components["schemas"]["Topic"][];
        };
        /** GraphPage */
        GraphPage: {
            center: components["schemas"]["GraphNode"];
            details: components["schemas"]["GraphNodeDetails"];
            /** Neighbors */
            neighbors: components["schemas"]["GraphNeighbor"][];
            /** Next Offset */
            next_offset: number | null;
        };
        /** GraphQuery */
        GraphQuery: {
            /**
             * Statement
             * @description A read-only Cypher statement returning nodes, relationships, or paths.
             */
            statement: string;
        };
        /**
         * GraphRelationship
         * @enum {string}
         */
        GraphRelationship: "APPLIES_TO" | "ANNOTATES" | "SUPPORTS" | "CHALLENGES" | "REFERENCES" | "EXCEPTION_TO" | "SUPERSEDES" | "ABOUT";
        /** GuidanceContent */
        GuidanceContent: {
            /** @description Where the guidance applies. Omit it for the whole repository. */
            scope?: components["schemas"]["LearningScope"];
            /**
             * Exception To
             * @description Current revisions this guidance overrides where their scopes overlap.
             * @default []
             */
            exception_to: components["schemas"]["LearningRef"][];
            /**
             * Supersedes
             * @description Current revisions this guidance permanently replaces everywhere.
             * @default []
             */
            supersedes: components["schemas"]["LearningRef"][];
            /**
             * Guidance
             * @description The rule, preference, or risk an agent should act on.
             */
            guidance: string;
            /**
             * Rationale
             * @description Why the guidance matters, when the evidence says.
             */
            rationale?: string | null;
            /**
             * Applicability
             * @description The condition under which the guidance applies.
             */
            applicability?: string | null;
            /**
             * Limitation
             * @description Known exceptions or boundaries of the guidance.
             */
            limitation?: string | null;
            /**
             * @description explicit when the evidence states the guidance; inferred when the guidance generalizes beyond its wording.
             * @default explicit
             */
            derivation: components["schemas"]["Derivation"];
            /**
             * @description explicit when the evidence states the rationale; inferred when the rationale is a proposed explanation.
             * @default explicit
             */
            rationale_derivation: components["schemas"]["Derivation"];
            /**
             * Annotations
             * @description Assessments of specific files or modules supported by this revision's evidence. The list replaces the previous revision's annotations.
             * @default []
             */
            annotations: components["schemas"]["ScopeAnnotation"][];
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /**
         * HistoryOutcome
         * @enum {string}
         */
        HistoryOutcome: "automatic_keep" | "accepted" | "dismissed";
        /**
         * JobStatus
         * @enum {string}
         */
        JobStatus: "pending" | "processing" | "completed" | "failed";
        /** Learning */
        Learning: {
            /**
             * Id
             * Format: uuid
             * @description Learning ID; it stays the same across revisions.
             */
            id: string;
            /** @default shared */
            audience: components["schemas"]["Audience"];
            /** @description active learnings can be recalled; retired ones remain only for history. */
            status: components["schemas"]["LearningStatus"];
            /**
             * Current Revision
             * @description Number of the latest revision.
             */
            current_revision: number;
            /**
             * Created At
             * Format: date-time
             * @description When the learning was created.
             */
            created_at: string;
            /**
             * Updated At
             * Format: date-time
             * @description When the learning last changed.
             */
            updated_at: string;
            /**
             * Created By
             * @description Actor whose submission created this learning, when known.
             */
            created_by?: string | null;
            /**
             * Retired By
             * @description Actor who retired this learning, when known.
             */
            retired_by?: string | null;
            /**
             * Retired At
             * @description When the learning was retired.
             */
            retired_at?: string | null;
            /**
             * Retirement Reason
             * @description Why the learning was retired.
             */
            retirement_reason?: string | null;
            /**
             * Superseded By
             * @description Revisions of other learnings that replace the current revision.
             * @default []
             */
            superseded_by: components["schemas"]["LearningRef"][];
            /**
             * Revisions
             * @description Every revision, oldest first.
             */
            revisions: components["schemas"]["LearningRevision"][];
            /**
             * Topics
             * @description Optional topics shared by all revisions of this learning.
             * @default []
             */
            topics: components["schemas"]["Topic"][];
        };
        /** LearningPage */
        LearningPage: {
            /** Items */
            items: components["schemas"]["LearningSummary"][];
            /** Next Offset */
            next_offset: number | null;
        };
        /** LearningRef */
        LearningRef: {
            /**
             * Learning Id
             * Format: uuid
             * @description ID of the learning.
             */
            learning_id: string;
            /**
             * Revision
             * @description Revision number within that learning.
             */
            revision: number;
        };
        /** LearningRevision */
        LearningRevision: {
            /** @description Where the guidance applies. Omit it for the whole repository. */
            scope?: components["schemas"]["LearningScope"];
            /**
             * Exception To
             * @description Current revisions this guidance overrides where their scopes overlap.
             * @default []
             */
            exception_to: components["schemas"]["LearningRef"][];
            /**
             * Supersedes
             * @description Current revisions this guidance permanently replaces everywhere.
             * @default []
             */
            supersedes: components["schemas"]["LearningRef"][];
            /**
             * Guidance
             * @description The rule, preference, or risk an agent should act on.
             */
            guidance: string;
            /**
             * Rationale
             * @description Why the guidance matters, when the evidence says.
             */
            rationale?: string | null;
            /**
             * Applicability
             * @description The condition under which the guidance applies.
             */
            applicability?: string | null;
            /**
             * Limitation
             * @description Known exceptions or boundaries of the guidance.
             */
            limitation?: string | null;
            /**
             * @description explicit when the evidence states the guidance; inferred when the guidance generalizes beyond its wording.
             * @default explicit
             */
            derivation: components["schemas"]["Derivation"];
            /**
             * @description explicit when the evidence states the rationale; inferred when the rationale is a proposed explanation.
             * @default explicit
             */
            rationale_derivation: components["schemas"]["Derivation"];
            /**
             * Annotations
             * @description Assessments of specific files or modules supported by this revision's evidence. The list replaces the previous revision's annotations.
             * @default []
             */
            annotations: components["schemas"]["ScopeAnnotation"][];
            /**
             * Id
             * Format: uuid
             * @description Database ID of this revision.
             */
            id: string;
            /**
             * Number
             * @description Revision number within the learning, starting at 1.
             */
            number: number;
            /**
             * Created At
             * Format: date-time
             * @description When this revision was saved.
             */
            created_at: string;
            /**
             * Created By
             * @description Actor who saved or approved this revision, when known.
             */
            created_by?: string | null;
            /** @description Primary evidence submitted with this revision. */
            evidence: components["schemas"]["Evidence"];
            /**
             * Citations
             * @description Every source this revision cites, with quotes and stances.
             * @default []
             */
            citations: components["schemas"]["EvidenceCitation"][];
        };
        /** LearningScope */
        LearningScope: {
            /**
             * Files
             * @description Repository-relative files the guidance applies to. Leave files and modules empty to apply it to the whole repository.
             * @default []
             */
            files: string[];
            /**
             * Modules
             * @description Names of defined modules the guidance applies to. The modules tool lists them.
             * @default []
             */
            modules: string[];
        };
        /**
         * LearningStatus
         * @enum {string}
         */
        LearningStatus: "active" | "retired";
        /** LearningSummary */
        LearningSummary: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            audience: components["schemas"]["Audience"];
            /** Created By */
            created_by: string | null;
            /** Revision */
            revision: number;
            /** Guidance */
            guidance: string;
            /** Applicability */
            applicability: string | null;
            /** Files */
            files: string[];
            /** Modules */
            modules: string[];
            status: components["schemas"]["Lifecycle"];
            /** Risks */
            risks: components["schemas"]["RiskLevel"][];
            /** Tags */
            tags: components["schemas"]["ScopeTag"][];
            /** Topics */
            topics: components["schemas"]["Topic"][];
        };
        /**
         * Lifecycle
         * @enum {string}
         */
        Lifecycle: "active" | "retired" | "superseded" | "all";
        /**
         * MessageRole
         * @enum {string}
         */
        MessageRole: "user" | "assistant";
        /** ModuleInput */
        ModuleInput: {
            /**
             * Name
             * @description Module name used in scopes.
             */
            name: string;
            /**
             * Patterns
             * @description Repository-relative globs matched against whole paths. '*' stays within one directory; '**' spans directories.
             */
            patterns: string[];
        };
        /**
         * NodeKind
         * @enum {string}
         */
        NodeKind: "revision" | "evidence" | "file" | "module" | "topic";
        /** Proposal */
        Proposal: {
            /**
             * Id
             * Format: uuid
             * @description Proposal ID.
             */
            id: string;
            /**
             * Submitted By
             * @description Actor who started the extraction, when known.
             */
            submitted_by?: string | null;
            /**
             * Proposed By
             * @description Service that generated this proposal, when known.
             */
            proposed_by?: string | null;
            /**
             * Edited By
             * @description Actor who last edited this proposal, when known.
             */
            edited_by?: string | null;
            /**
             * Reviewed By
             * @description Actor who accepted or dismissed the proposal, when known.
             */
            reviewed_by?: string | null;
            /** @description Review state. */
            status: components["schemas"]["ReviewStatus"];
            /**
             * Version
             * @description Increases with each edit or review; send it as expected_version.
             */
            version: number;
            /** @description Current suggestion, including reviewer edits. */
            content: components["schemas"]["ProposalContent"];
            /** @description The suggestion as first extracted. */
            original_content: components["schemas"]["ProposalContent"];
            /** @description Evidence the proposal was extracted from. */
            evidence: components["schemas"]["Evidence"];
            /**
             * Related Evidence
             * @description Other sources cited by the proposal or its target revision.
             */
            related_evidence?: components["schemas"]["Evidence"][];
            /** @description The target revision, for reinforce and revise proposals. */
            target_content?: components["schemas"]["LearningRevision"] | null;
            /**
             * Created At
             * Format: date-time
             * @description When the proposal was extracted.
             */
            created_at: string;
            /**
             * Updated At
             * Format: date-time
             * @description When the proposal last changed.
             */
            updated_at: string;
            /**
             * Learning Id
             * @description Learning created or changed when the proposal was accepted.
             */
            learning_id?: string | null;
            /**
             * Review Reason
             * @description Reason given when it was accepted or dismissed.
             */
            review_reason?: string | null;
        };
        /**
         * ProposalAction
         * @enum {string}
         */
        ProposalAction: "create" | "reinforce" | "revise";
        /** ProposalContent */
        ProposalContent: {
            /** @description Where the guidance applies. Omit it for the whole repository. */
            scope?: components["schemas"]["LearningScope"];
            /**
             * Exception To
             * @description Current revisions this guidance overrides where their scopes overlap.
             * @default []
             */
            exception_to: components["schemas"]["LearningRef"][];
            /**
             * Supersedes
             * @description Current revisions this guidance permanently replaces everywhere.
             * @default []
             */
            supersedes: components["schemas"]["LearningRef"][];
            /**
             * Guidance
             * @description The rule, preference, or risk an agent should act on.
             */
            guidance: string;
            /**
             * Rationale
             * @description Why the guidance matters, when the evidence says.
             */
            rationale?: string | null;
            /**
             * Applicability
             * @description The condition under which the guidance applies.
             */
            applicability?: string | null;
            /**
             * Limitation
             * @description Known exceptions or boundaries of the guidance.
             */
            limitation?: string | null;
            /**
             * @description explicit when the evidence states the guidance; inferred when the guidance generalizes beyond its wording.
             * @default explicit
             */
            derivation: components["schemas"]["Derivation"];
            /**
             * @description explicit when the evidence states the rationale; inferred when the rationale is a proposed explanation.
             * @default explicit
             */
            rationale_derivation: components["schemas"]["Derivation"];
            /**
             * Annotations
             * @description Assessments of specific files or modules supported by this revision's evidence. The list replaces the previous revision's annotations.
             * @default []
             */
            annotations: components["schemas"]["ScopeAnnotation"][];
            /**
             * @description Shared repository guidance or a personal preference of the submitter. Preserve the target's audience.
             * @default shared
             */
            audience: components["schemas"]["Audience"];
            /**
             * Quote
             * @description Verbatim passage from the proposal's own evidence that supports or challenges the guidance.
             */
            quote: string;
            /**
             * @description Whether the proposal's evidence supports or challenges the guidance.
             * @default supports
             */
            evidence_stance: components["schemas"]["EvidenceStance"];
            /**
             * Citations
             * @description Additional saved sources to cite. Do not repeat the proposal's own evidence here.
             * @default []
             */
            citations: components["schemas"]["EvidenceReference"][];
            /**
             * @description create a new learning; reinforce the target with new evidence and unchanged guidance; or revise the target's guidance.
             * @default create
             */
            action: components["schemas"]["ProposalAction"];
            /** @description Current revision to reinforce or revise; null for create. */
            target?: components["schemas"]["LearningRef"] | null;
        };
        /** ProposalEdit */
        ProposalEdit: {
            /**
             * Expected Version
             * @description Proposal version you inspected. The edit fails if it changed.
             */
            expected_version: number;
            /** @description Complete replacement content. */
            content: components["schemas"]["ProposalContent"];
        };
        /**
         * ReviewKind
         * @enum {string}
         */
        ReviewKind: "proposal" | "consolidation";
        /** ReviewPage */
        ReviewPage: {
            /** Items */
            items: components["schemas"]["ReviewSummary"][];
            /**
             * Next Offset
             * @description Offset for the next page, if any.
             */
            next_offset: number | null;
        };
        /** ReviewRequest */
        ReviewRequest: {
            /**
             * Expected Version
             * @description Version you inspected. The review fails if it changed.
             */
            expected_version: number;
            /**
             * Reason
             * @description Why you accepted or dismissed it.
             */
            reason: string;
        };
        /**
         * ReviewStatus
         * @enum {string}
         */
        ReviewStatus: "pending" | "accepted" | "dismissed";
        /** ReviewSummary */
        ReviewSummary: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            audience: components["schemas"]["Audience"];
            kind: components["schemas"]["ReviewKind"];
            /** Action */
            action: string;
            /** Guidance */
            guidance: string;
        };
        /**
         * RiskLevel
         * @enum {string}
         */
        RiskLevel: "low" | "medium" | "high";
        /**
         * ScopeAnnotation
         * @description An evidence-backed assessment of specific files or modules.
         */
        ScopeAnnotation: {
            /** @description Files or modules the assessment describes; name at least one. */
            scope: components["schemas"]["LearningScope"];
            /**
             * Tags
             * @description Traits of the code in this scope.
             * @default []
             */
            tags: components["schemas"]["ScopeTag"][];
            /** @description How much care changes in this scope need. */
            risk_level?: components["schemas"]["RiskLevel"] | null;
            /**
             * @description explicit when the evidence states this assessment; inferred when it interprets the evidence.
             * @default inferred
             */
            derivation: components["schemas"]["Derivation"];
            /**
             * Reason
             * @description Why the scope has these traits or this risk.
             */
            reason: string;
            /**
             * Applicability
             * @description Which operations or changes the assessment concerns.
             */
            applicability: string;
            /**
             * Limitation
             * @description Cases the assessment does not cover.
             */
            limitation?: string | null;
        };
        /**
         * ScopeTag
         * @enum {string}
         */
        ScopeTag: "high_volume" | "shared_infrastructure" | "concurrency_sensitive" | "security_boundary" | "compatibility_boundary" | "generated";
        /** SynthesisLearning */
        SynthesisLearning: {
            /** @default shared */
            audience: components["schemas"]["Audience"];
            /** Created By */
            created_by?: string | null;
            /** @description The learning revision being compared. */
            target: components["schemas"]["LearningRef"];
            /** @description That revision's guidance, scope, and evidence. */
            content: components["schemas"]["LearningRevision"];
        };
        /** Topic */
        Topic: {
            /**
             * Name
             * @description The topic's display name.
             */
            name: string;
            /**
             * Description
             * @description Which learnings this topic covers.
             */
            description?: string | null;
            /**
             * Id
             * Format: uuid
             * @description Stable topic ID within the repository.
             */
            id: string;
        };
        /** TopicAssignment */
        TopicAssignment: {
            /**
             * Expected Topic Names
             * @description Topic names shown before this edit.
             */
            expected_topic_names: string[];
            /**
             * Topic Names
             * @description The learning's replacement topic list.
             */
            topic_names: string[];
        };
        /** ValidationError */
        ValidationError: {
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
            /** Input */
            input?: unknown;
            /** Context */
            ctx?: Record<string, never>;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    learning_list_api_explorer_learnings_get: {
        parameters: {
            query?: {
                /** @description Search active guidance and match exact topic names. */
                q?: string;
                file?: string | null;
                module?: string | null;
                repository?: boolean;
                risk?: components["schemas"]["RiskLevel"] | null;
                tag?: components["schemas"]["ScopeTag"] | null;
                /** @description Only include learnings about this topic. */
                topic?: string | null;
                creator?: string | components["schemas"]["CreatorFilter"] | null;
                audience?: components["schemas"]["Audience"] | "mine" | null;
                status?: components["schemas"]["Lifecycle"];
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LearningPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    learning_detail_api_explorer_learnings__identifier__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identifier: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Learning"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    topics_api_explorer_topics_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Topic"][];
                };
            };
        };
    };
    assign_topics_api_explorer_learnings__identifier__topics_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identifier: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TopicAssignment"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Topic"][];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    actors_api_explorer_actors_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Actor"][];
                };
            };
        };
    };
    modules_api_explorer_modules_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModuleInput"][];
                };
            };
        };
    };
    network_api_explorer_graph_network_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GraphNetwork"];
                };
            };
        };
    };
    cypher_api_explorer_graph_query_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GraphQuery"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GraphNetwork"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    graph_api_explorer_graph_get: {
        parameters: {
            query: {
                kind: components["schemas"]["NodeKind"];
                identifier: string;
                revision?: number | null;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GraphPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    pending_api_explorer_reviews_get: {
        parameters: {
            query?: {
                learning_id?: string | null;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReviewPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    history_api_explorer_history_get: {
        parameters: {
            query?: {
                outcome?: components["schemas"]["HistoryOutcome"];
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConsolidationHistoryPage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    proposal_api_explorer_proposals__identifier__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identifier: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    edit_proposal_api_explorer_proposals__identifier__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identifier: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProposalEdit"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    consolidation_api_explorer_consolidations__identifier__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identifier: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Consolidation"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    edit_consolidation_api_explorer_consolidations__identifier__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                identifier: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConsolidationEdit"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Consolidation"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    review_proposal_api_explorer_proposals__identifier__decision_post: {
        parameters: {
            query: {
                accept: boolean;
            };
            header?: never;
            path: {
                identifier: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReviewRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Proposal"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    review_consolidation_api_explorer_consolidations__identifier__decision_post: {
        parameters: {
            query: {
                accept: boolean;
            };
            header?: never;
            path: {
                identifier: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReviewRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Consolidation"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    me_api_me_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Actor"] | null;
                };
            };
        };
    };
}
