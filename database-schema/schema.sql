--
-- PostgreSQL database dump
--

\restrict T3IHAfD7RnGemuUhHeUmAaiXYRWLXCClh96IvjXv7UcoZYTKvH3jbtzS78Z326h

-- Dumped from database version 16.16 (Debian 16.16-1.pgdg12+1)
-- Dumped by pg_dump version 16.16 (Debian 16.16-1.pgdg12+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: pgcrypto; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;


--
-- Name: EXTENSION pgcrypto; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pgcrypto IS 'cryptographic functions';


--
-- Name: vector; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;


--
-- Name: EXTENSION vector; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: agent_delegation_rules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_delegation_rules (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    source_agent_id uuid NOT NULL,
    target_agent_id uuid NOT NULL,
    task_trigger character varying(255) NOT NULL,
    max_depth integer NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.agent_delegation_rules FORCE ROW LEVEL SECURITY;


--
-- Name: agent_execution_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_execution_runs (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid,
    conversation_id uuid,
    channel character varying(32) NOT NULL,
    user_request text NOT NULL,
    intent character varying(120) NOT NULL,
    status character varying(32) NOT NULL,
    plan_json json NOT NULL,
    context_json json NOT NULL,
    final_response text NOT NULL,
    total_cost_inr double precision NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.agent_execution_runs FORCE ROW LEVEL SECURITY;


--
-- Name: agent_execution_steps; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_execution_steps (
    id uuid NOT NULL,
    run_id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    step_key character varying(64) NOT NULL,
    step_order integer NOT NULL,
    title character varying(255) NOT NULL,
    assigned_agent_slug character varying(120) NOT NULL,
    tool_name character varying(160) NOT NULL,
    parallel_group character varying(64),
    depends_on_json json NOT NULL,
    status character varying(32) NOT NULL,
    input_json json NOT NULL,
    output_json json NOT NULL,
    verification_status character varying(32) NOT NULL,
    error_message text NOT NULL,
    latency_ms integer NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    selection_reason character varying(255) DEFAULT ''::character varying NOT NULL,
    failure_class character varying(64) DEFAULT ''::character varying NOT NULL
);

ALTER TABLE ONLY public.agent_execution_steps FORCE ROW LEVEL SECURITY;


--
-- Name: agent_knowledge_bases; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_knowledge_bases (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    knowledge_base_id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.agent_knowledge_bases FORCE ROW LEVEL SECURITY;


--
-- Name: agent_routines; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_routines (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    name character varying(120) NOT NULL,
    interval_minutes integer NOT NULL,
    task_prompt text NOT NULL,
    is_active boolean NOT NULL,
    last_run_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.agent_routines FORCE ROW LEVEL SECURITY;


--
-- Name: agent_run_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_run_logs (
    id uuid NOT NULL,
    agent_id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    trigger_type character varying(32) NOT NULL,
    status character varying(32) NOT NULL,
    duration_ms integer NOT NULL,
    actions_taken_json json NOT NULL,
    summary text NOT NULL,
    error_detail text NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.agent_run_logs FORCE ROW LEVEL SECURITY;


--
-- Name: agent_schedule_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_schedule_configs (
    id uuid NOT NULL,
    agent_id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    persona_tone character varying(64) NOT NULL,
    persona_goal text NOT NULL,
    guardrails text NOT NULL,
    fast_model_id uuid,
    deep_model_id uuid,
    short_query_max_words integer NOT NULL,
    bg_enabled boolean NOT NULL,
    schedule_frequency character varying(32) NOT NULL,
    active_start_time character varying(16) NOT NULL,
    active_end_time character varying(16) NOT NULL,
    bg_task_prompt text NOT NULL,
    is_running boolean NOT NULL,
    started_at timestamp with time zone,
    last_run_at timestamp with time zone,
    total_runs integer NOT NULL,
    total_errors integer NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    max_actions_per_run integer DEFAULT 5 NOT NULL,
    daily_cost_cap_inr double precision DEFAULT 100.0 NOT NULL,
    allowed_tool_names_json json DEFAULT '[]'::json NOT NULL,
    heartbeat_interval_minutes integer DEFAULT 0 NOT NULL,
    runner_type character varying(32) DEFAULT 'internal'::character varying NOT NULL,
    external_webhook_url character varying(500) DEFAULT ''::character varying NOT NULL,
    external_secret character varying(255) DEFAULT ''::character varying NOT NULL,
    fallback_model_ids_json json DEFAULT '[]'::json NOT NULL
);

ALTER TABLE ONLY public.agent_schedule_configs FORCE ROW LEVEL SECURITY;


--
-- Name: agent_tools; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_tools (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    tool_id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.agent_tools FORCE ROW LEVEL SECURITY;


--
-- Name: agent_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_versions (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    version integer DEFAULT 1 NOT NULL,
    status character varying(24) DEFAULT 'draft'::character varying NOT NULL,
    domain_adapter character varying(32) DEFAULT 'general'::character varying NOT NULL,
    spec_json json DEFAULT '{}'::json NOT NULL,
    created_by_user_id uuid,
    activated_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.agent_versions FORCE ROW LEVEL SECURITY;


--
-- Name: agents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agents (
    id uuid NOT NULL,
    tenant_id uuid,
    name character varying(255) NOT NULL,
    slug character varying(120) NOT NULL,
    public_slug character varying(140) NOT NULL,
    industry character varying(64) NOT NULL,
    system_prompt text NOT NULL,
    llm_provider character varying(64) NOT NULL,
    llm_model character varying(120) NOT NULL,
    temperature double precision NOT NULL,
    is_public boolean NOT NULL,
    status character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    model_config_id uuid,
    published_version integer DEFAULT 1 NOT NULL,
    published_snapshot_json json,
    previous_snapshot_json json,
    template_public boolean DEFAULT false NOT NULL,
    template_meta_json json
);

ALTER TABLE ONLY public.agents FORCE ROW LEVEL SECURITY;


--
-- Name: ai_model_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_model_configs (
    id uuid NOT NULL,
    tenant_id uuid,
    display_name character varying(120) NOT NULL,
    provider character varying(64) NOT NULL,
    model_id character varying(160) NOT NULL,
    base_url character varying(500) NOT NULL,
    vault_entry_id uuid,
    is_default boolean NOT NULL,
    is_active boolean NOT NULL,
    created_at timestamp with time zone NOT NULL,
    input_cost_per_1k_usd double precision DEFAULT 0.0005 NOT NULL,
    output_cost_per_1k_usd double precision DEFAULT 0.0015 NOT NULL,
    is_public boolean DEFAULT false NOT NULL
);

ALTER TABLE ONLY public.ai_model_configs FORCE ROW LEVEL SECURITY;


--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: api_connections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.api_connections (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    name character varying(255) NOT NULL,
    base_url character varying(500) NOT NULL,
    auth_type character varying(32) NOT NULL,
    auth_header_name character varying(120),
    allow_private_network boolean NOT NULL,
    status character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    auth_in character varying(16) DEFAULT 'header'::character varying NOT NULL,
    vault_entry_id uuid,
    spec_version character varying(64) DEFAULT '1.0.0'::character varying NOT NULL,
    security_schemes_json json DEFAULT '[]'::json NOT NULL
);

ALTER TABLE ONLY public.api_connections FORCE ROW LEVEL SECURITY;


--
-- Name: api_request_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.api_request_logs (
    id uuid NOT NULL,
    tenant_id uuid,
    actor_user_id uuid,
    actor_email character varying(255) DEFAULT ''::character varying NOT NULL,
    method character varying(16) NOT NULL,
    path character varying(500) NOT NULL,
    status_code integer NOT NULL,
    ip_address character varying(64) DEFAULT ''::character varying NOT NULL,
    duration_ms integer DEFAULT 0 NOT NULL,
    request_body_json json,
    response_body_json json,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.api_request_logs FORCE ROW LEVEL SECURITY;


--
-- Name: api_tools; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.api_tools (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    connection_id uuid NOT NULL,
    name character varying(120) NOT NULL,
    description text NOT NULL,
    http_method character varying(16) NOT NULL,
    path character varying(500) NOT NULL,
    parameters_schema json NOT NULL,
    risk_level character varying(32) NOT NULL,
    status character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    audience_role character varying(64) DEFAULT 'all'::character varying NOT NULL,
    event_hooks_json json DEFAULT '{}'::json NOT NULL,
    requires_confirmation boolean DEFAULT false NOT NULL,
    response_mapping_json json DEFAULT '{}'::json NOT NULL,
    example_input_json json DEFAULT '{}'::json NOT NULL,
    example_output_json json DEFAULT '{}'::json NOT NULL,
    version integer DEFAULT 1 NOT NULL,
    operation_id character varying(160) DEFAULT ''::character varying NOT NULL,
    schema_hash character varying(64) DEFAULT ''::character varying NOT NULL,
    capability_group character varying(80) DEFAULT 'general'::character varying NOT NULL,
    last_tested_at timestamp with time zone,
    last_test_status character varying(32) DEFAULT 'untested'::character varying NOT NULL,
    capability_key character varying(120) DEFAULT ''::character varying NOT NULL,
    effect_class character varying(32) DEFAULT 'unknown'::character varying NOT NULL
);

ALTER TABLE ONLY public.api_tools FORCE ROW LEVEL SECURITY;


--
-- Name: approval_requests; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.approval_requests (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid,
    conversation_id uuid,
    flow_run_id uuid,
    action_type character varying(64) NOT NULL,
    payload_json json NOT NULL,
    payload_hash character varying(64) NOT NULL,
    idempotency_key character varying(120) NOT NULL,
    status character varying(32) NOT NULL,
    reviewed_by_user_id uuid,
    review_note text,
    result_json json,
    created_at timestamp with time zone NOT NULL,
    reviewed_at timestamp with time zone
);

ALTER TABLE ONLY public.approval_requests FORCE ROW LEVEL SECURITY;


--
-- Name: audit_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_logs (
    id uuid NOT NULL,
    tenant_id uuid,
    actor_user_id uuid,
    action character varying(120) NOT NULL,
    target_type character varying(64) NOT NULL,
    target_id character varying(120),
    details_json json,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.audit_logs FORCE ROW LEVEL SECURITY;


--
-- Name: broadcast_campaigns; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.broadcast_campaigns (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    name character varying(255) NOT NULL,
    channel character varying(32) NOT NULL,
    template_id uuid,
    recipients_json json NOT NULL,
    sent_count integer NOT NULL,
    failed_count integer NOT NULL,
    status character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.broadcast_campaigns FORCE ROW LEVEL SECURITY;


--
-- Name: broadcast_offers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.broadcast_offers (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    lead_record_id uuid NOT NULL,
    target_profile_id uuid,
    target_identifier character varying(160) DEFAULT ''::character varying NOT NULL,
    target_name character varying(160) DEFAULT ''::character varying NOT NULL,
    title character varying(200) DEFAULT ''::character varying NOT NULL,
    summary_masked text DEFAULT ''::text NOT NULL,
    customer_payout_minor integer DEFAULT 0 NOT NULL,
    claim_fee_minor integer DEFAULT 0 NOT NULL,
    currency character varying(8) DEFAULT 'INR'::character varying NOT NULL,
    payment_link_id uuid,
    lock_expires_at timestamp with time zone,
    status character varying(32) DEFAULT 'sent'::character varying NOT NULL,
    unlocked_details_json json DEFAULT '{}'::json NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: business_blueprints; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.business_blueprints (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    version integer NOT NULL,
    source_json json NOT NULL,
    blueprint_json json NOT NULL,
    evidence_json json NOT NULL,
    overall_confidence double precision NOT NULL,
    created_by_user_id uuid,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: business_invoices; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.business_invoices (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    lead_record_id uuid,
    quotation_id uuid,
    payment_transaction_id uuid,
    customer_profile_id uuid,
    invoice_number character varying(64) NOT NULL,
    invoice_type character varying(24) DEFAULT 'tax_invoice'::character varying NOT NULL,
    domain_adapter character varying(32) DEFAULT 'general'::character varying NOT NULL,
    seller_details_json json DEFAULT '{}'::json NOT NULL,
    buyer_details_json json DEFAULT '{}'::json NOT NULL,
    line_items_snapshot_json json DEFAULT '[]'::json NOT NULL,
    currency character varying(8) DEFAULT 'INR'::character varying NOT NULL,
    subtotal_minor integer DEFAULT 0 NOT NULL,
    discount_minor integer DEFAULT 0 NOT NULL,
    tax_minor integer DEFAULT 0 NOT NULL,
    tax_breakup_json json DEFAULT '{}'::json NOT NULL,
    total_minor integer DEFAULT 0 NOT NULL,
    paid_minor integer DEFAULT 0 NOT NULL,
    balance_due_minor integer DEFAULT 0 NOT NULL,
    status character varying(24) DEFAULT 'paid'::character varying NOT NULL,
    pdf_file_id uuid,
    issued_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.business_invoices FORCE ROW LEVEL SECURITY;


--
-- Name: business_rules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.business_rules (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    name character varying(160) NOT NULL,
    rule_type character varying(48) NOT NULL,
    applies_to_item_type character varying(32) DEFAULT 'all'::character varying NOT NULL,
    description character varying(500) DEFAULT ''::character varying NOT NULL,
    condition_json json DEFAULT '{}'::json NOT NULL,
    action_json json DEFAULT '{}'::json NOT NULL,
    priority integer DEFAULT 100 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.business_rules FORCE ROW LEVEL SECURITY;


--
-- Name: capability_matrix; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.capability_matrix (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    blueprint_id uuid,
    capability_key character varying(120) NOT NULL,
    title character varying(200) NOT NULL,
    mode character varying(24) NOT NULL,
    backing_json json NOT NULL,
    missing_json json NOT NULL,
    confidence double precision NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: catalog_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.catalog_items (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    item_type character varying(32) DEFAULT 'product'::character varying NOT NULL,
    sku_code character varying(64) NOT NULL,
    name character varying(200) NOT NULL,
    category character varying(80) DEFAULT 'general'::character varying NOT NULL,
    description text DEFAULT ''::text NOT NULL,
    unit character varying(32) DEFAULT 'unit'::character varying NOT NULL,
    base_price_minor integer DEFAULT 0 NOT NULL,
    currency character varying(8) DEFAULT 'INR'::character varying NOT NULL,
    tax_rate_bps integer DEFAULT 0 NOT NULL,
    hsn_sac_code character varying(32) DEFAULT ''::character varying NOT NULL,
    stock_qty integer,
    checkout_mode character varying(32) DEFAULT 'quote_first'::character varying NOT NULL,
    install_url_android character varying(500) DEFAULT ''::character varying NOT NULL,
    install_url_ios character varying(500) DEFAULT ''::character varying NOT NULL,
    attributes_json json DEFAULT '{}'::json NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.catalog_items FORCE ROW LEVEL SECURITY;


--
-- Name: channel_outbox; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.channel_outbox (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    channel character varying(32) NOT NULL,
    recipient character varying(255) NOT NULL,
    payload_json json NOT NULL,
    status character varying(24) NOT NULL,
    attempts integer NOT NULL,
    max_attempts integer NOT NULL,
    last_error text NOT NULL,
    next_retry_at timestamp with time zone,
    sent_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.channel_outbox FORCE ROW LEVEL SECURITY;


--
-- Name: contacts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.contacts (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    channel character varying(32) NOT NULL,
    external_id character varying(255) NOT NULL,
    display_name character varying(255) NOT NULL,
    phone_e164 character varying(64),
    email character varying(255),
    tags_json json NOT NULL,
    last_message_preview character varying(300) NOT NULL,
    last_message_at timestamp with time zone,
    unread_count integer NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.contacts FORCE ROW LEVEL SECURITY;


--
-- Name: conversation_feedback; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversation_feedback (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    customer_profile_id uuid,
    external_user_id character varying(255),
    rating integer,
    dismissed boolean DEFAULT false NOT NULL,
    prompt_question text DEFAULT ''::text NOT NULL,
    selected_tags_json json DEFAULT '[]'::json NOT NULL,
    comment text DEFAULT ''::text NOT NULL,
    topic_label character varying(64) DEFAULT 'general'::character varying NOT NULL,
    sentiment character varying(24) DEFAULT 'neutral'::character varying NOT NULL,
    conversation_summary text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.conversation_feedback FORCE ROW LEVEL SECURITY;


--
-- Name: conversations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversations (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    channel character varying(32) NOT NULL,
    external_user_id character varying(255),
    title character varying(255),
    status character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    session_number integer DEFAULT 1 NOT NULL,
    session_summary text DEFAULT ''::text NOT NULL,
    feedback_state character varying(24) DEFAULT 'none'::character varying NOT NULL,
    ended_at timestamp with time zone
);

ALTER TABLE ONLY public.conversations FORCE ROW LEVEL SECURITY;


--
-- Name: cost_ledger_entries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.cost_ledger_entries (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid,
    model_tier character varying(16) NOT NULL,
    model_id character varying(160) NOT NULL,
    input_tokens integer NOT NULL,
    output_tokens integer NOT NULL,
    actual_cost_inr double precision NOT NULL,
    baseline_deep_cost_inr double precision NOT NULL,
    saved_inr double precision NOT NULL,
    created_at timestamp with time zone NOT NULL,
    provider character varying(64) DEFAULT ''::character varying NOT NULL,
    channel character varying(32) DEFAULT ''::character varying NOT NULL,
    tool_name character varying(120) DEFAULT ''::character varying NOT NULL,
    correlation_id character varying(64) DEFAULT ''::character varying NOT NULL,
    idempotency_key character varying(128),
    category character varying(24) DEFAULT 'llm'::character varying NOT NULL,
    plan_id uuid
);

ALTER TABLE ONLY public.cost_ledger_entries FORCE ROW LEVEL SECURITY;


--
-- Name: customer_profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.customer_profiles (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    external_user_id character varying(255) NOT NULL,
    channel character varying(32) DEFAULT 'web_public'::character varying NOT NULL,
    display_name character varying(255) DEFAULT ''::character varying NOT NULL,
    email character varying(255) DEFAULT ''::character varying NOT NULL,
    phone character varying(64) DEFAULT ''::character varying NOT NULL,
    tags_json json DEFAULT '[]'::json NOT NULL,
    preferences_json json DEFAULT '{}'::json NOT NULL,
    short_memory_json json DEFAULT '[]'::json NOT NULL,
    long_memory_summary text DEFAULT ''::text NOT NULL,
    last_seen_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    password_hash character varying(255) DEFAULT ''::character varying NOT NULL,
    audience_role character varying(64) DEFAULT 'customer'::character varying NOT NULL
);

ALTER TABLE ONLY public.customer_profiles FORCE ROW LEVEL SECURITY;


--
-- Name: document_chunks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.document_chunks (
    id uuid NOT NULL,
    tenant_id uuid,
    knowledge_base_id uuid NOT NULL,
    document_id uuid NOT NULL,
    chunk_index integer NOT NULL,
    page_number integer NOT NULL,
    content text NOT NULL,
    token_count integer NOT NULL,
    embedding_vector json,
    metadata_json json,
    created_at timestamp with time zone NOT NULL,
    embedding_vec public.vector(1536),
    section_title character varying(255) DEFAULT ''::character varying NOT NULL,
    paragraph_index integer DEFAULT 0 NOT NULL
);

ALTER TABLE ONLY public.document_chunks FORCE ROW LEVEL SECURITY;


--
-- Name: documents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.documents (
    id uuid NOT NULL,
    tenant_id uuid,
    knowledge_base_id uuid NOT NULL,
    filename character varying(255) NOT NULL,
    content_type character varying(120) NOT NULL,
    file_size_bytes integer NOT NULL,
    storage_path character varying(500) NOT NULL,
    status character varying(32) NOT NULL,
    error_message text,
    created_at timestamp with time zone NOT NULL,
    version integer DEFAULT 1 NOT NULL,
    checksum character varying(128) DEFAULT ''::character varying NOT NULL,
    source character varying(64) DEFAULT 'upload'::character varying NOT NULL,
    owner character varying(255) DEFAULT ''::character varying NOT NULL,
    visibility character varying(32) DEFAULT 'tenant'::character varying NOT NULL,
    deleted_at timestamp with time zone
);

ALTER TABLE ONLY public.documents FORCE ROW LEVEL SECURITY;


--
-- Name: email_delivery_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_delivery_logs (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    email_config_id uuid,
    conversation_id uuid,
    event_type character varying(64) NOT NULL,
    recipient_email character varying(255) NOT NULL,
    recipient_role character varying(32) NOT NULL,
    subject character varying(300) NOT NULL,
    provider_used character varying(32) NOT NULL,
    status character varying(32) NOT NULL,
    idempotency_key character varying(160) NOT NULL,
    error_detail text NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.email_delivery_logs FORCE ROW LEVEL SECURITY;


--
-- Name: email_drafts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_drafts (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid,
    conversation_id uuid,
    approval_request_id uuid,
    to_email character varying(255) NOT NULL,
    subject character varying(255) NOT NULL,
    body text NOT NULL,
    status character varying(32) NOT NULL,
    sent_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.email_drafts FORCE ROW LEVEL SECURITY;


--
-- Name: eval_suites; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.eval_suites (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    name character varying(255) NOT NULL,
    test_cases_json json NOT NULL,
    min_pass_rate double precision NOT NULL,
    last_pass_rate double precision,
    last_passed boolean,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.eval_suites FORCE ROW LEVEL SECURITY;


--
-- Name: flow_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.flow_runs (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    flow_id uuid NOT NULL,
    conversation_id uuid,
    status character varying(32) NOT NULL,
    current_node_id character varying(120),
    state_json json NOT NULL,
    steps_trace_json json NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.flow_runs FORCE ROW LEVEL SECURITY;


--
-- Name: flows; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.flows (
    id uuid NOT NULL,
    tenant_id uuid,
    agent_id uuid NOT NULL,
    name character varying(255) NOT NULL,
    description text NOT NULL,
    nodes_json json NOT NULL,
    edges_json json NOT NULL,
    is_active boolean NOT NULL,
    version integer NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    audience_role character varying(64) DEFAULT 'all'::character varying NOT NULL,
    industry character varying(64) DEFAULT 'general'::character varying NOT NULL,
    template_public boolean DEFAULT false NOT NULL
);

ALTER TABLE ONLY public.flows FORCE ROW LEVEL SECURITY;


--
-- Name: generated_files; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.generated_files (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    filename character varying(255) NOT NULL,
    content_type character varying(120) NOT NULL,
    storage_path character varying(500) NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.generated_files FORCE ROW LEVEL SECURITY;


--
-- Name: growth_campaign_links; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.growth_campaign_links (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    catalog_item_id uuid,
    agent_id uuid,
    short_code character varying(32) NOT NULL,
    title character varying(180) NOT NULL,
    campaign_type character varying(32) DEFAULT 'product_sell'::character varying NOT NULL,
    public_agent_slug character varying(120) DEFAULT ''::character varying NOT NULL,
    play_store_url character varying(600) DEFAULT ''::character varying NOT NULL,
    app_store_url character varying(600) DEFAULT ''::character varying NOT NULL,
    web_fallback_url character varying(600) DEFAULT ''::character varying NOT NULL,
    utm_source character varying(64) DEFAULT 'social'::character varying NOT NULL,
    utm_medium character varying(64) DEFAULT 'organic'::character varying NOT NULL,
    utm_campaign character varying(96) DEFAULT ''::character varying NOT NULL,
    promo_headline character varying(240) DEFAULT ''::character varying NOT NULL,
    promo_cta_label character varying(80) DEFAULT 'Buy / Get Quote Now'::character varying NOT NULL,
    clicks_count integer DEFAULT 0 NOT NULL,
    android_clicks integer DEFAULT 0 NOT NULL,
    ios_clicks integer DEFAULT 0 NOT NULL,
    web_clicks integer DEFAULT 0 NOT NULL,
    leads_count integer DEFAULT 0 NOT NULL,
    conversions_count integer DEFAULT 0 NOT NULL,
    revenue_minor integer DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    metadata_json json DEFAULT '{}'::json NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: ingestion_jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ingestion_jobs (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    knowledge_base_id uuid NOT NULL,
    document_id uuid NOT NULL,
    status character varying(32) NOT NULL,
    chunks_created integer NOT NULL,
    error_message text,
    created_at timestamp with time zone NOT NULL,
    completed_at timestamp with time zone
);

ALTER TABLE ONLY public.ingestion_jobs FORCE ROW LEVEL SECURITY;


--
-- Name: knowledge_bases; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.knowledge_bases (
    id uuid NOT NULL,
    tenant_id uuid,
    name character varying(255) NOT NULL,
    description text NOT NULL,
    embedding_provider character varying(64) NOT NULL,
    embedding_model character varying(120) NOT NULL,
    embedding_dimensions integer NOT NULL,
    created_at timestamp with time zone NOT NULL,
    audience_role character varying(64) DEFAULT 'all'::character varying NOT NULL,
    industry character varying(64) DEFAULT 'general'::character varying NOT NULL,
    template_public boolean DEFAULT false NOT NULL
);

ALTER TABLE ONLY public.knowledge_bases FORCE ROW LEVEL SECURITY;


--
-- Name: knowledge_gaps; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.knowledge_gaps (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    question_text text NOT NULL,
    normalized_key character varying(180) NOT NULL,
    occurrences integer NOT NULL,
    sample_conversation_ids_json json NOT NULL,
    source_reason character varying(48) NOT NULL,
    status character varying(24) NOT NULL,
    draft_answer text NOT NULL,
    requires_owner_review boolean NOT NULL,
    resolved_document_id uuid,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: lead_records; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lead_records (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    customer_profile_id uuid,
    agent_id uuid,
    conversation_id uuid,
    customer_name character varying(255) DEFAULT ''::character varying NOT NULL,
    contact_info character varying(255) DEFAULT ''::character varying NOT NULL,
    source_channel character varying(32) DEFAULT 'web_public'::character varying NOT NULL,
    intent_type character varying(64) DEFAULT 'lead'::character varying NOT NULL,
    ai_score character varying(16) DEFAULT 'warm'::character varying NOT NULL,
    ai_analysis_summary text DEFAULT ''::text NOT NULL,
    budget_or_value character varying(120) DEFAULT ''::character varying NOT NULL,
    follow_up_at timestamp with time zone,
    follow_up_channel character varying(32) DEFAULT 'whatsapp'::character varying NOT NULL,
    status character varying(32) DEFAULT 'new'::character varying NOT NULL,
    metadata_json json DEFAULT '{}'::json NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    reference_code character varying(64) DEFAULT ''::character varying NOT NULL,
    workflow_stage character varying(32) DEFAULT 'new'::character varying NOT NULL,
    domain_adapter character varying(32) DEFAULT 'general'::character varying NOT NULL,
    amount_minor integer DEFAULT 0 NOT NULL,
    paid_minor integer DEFAULT 0 NOT NULL,
    currency character varying(8) DEFAULT 'INR'::character varying NOT NULL,
    external_ref_id character varying(120) DEFAULT ''::character varying NOT NULL,
    closed_at timestamp with time zone,
    domain_payload_json json DEFAULT '{}'::json NOT NULL
);

ALTER TABLE ONLY public.lead_records FORCE ROW LEVEL SECURITY;


--
-- Name: login_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.login_logs (
    id uuid NOT NULL,
    tenant_id uuid,
    user_id uuid,
    email character varying(255) NOT NULL,
    ip_address character varying(64) DEFAULT ''::character varying NOT NULL,
    user_agent character varying(500) DEFAULT ''::character varying NOT NULL,
    status character varying(32) DEFAULT 'success'::character varying NOT NULL,
    failure_reason character varying(255) DEFAULT ''::character varying NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.login_logs FORCE ROW LEVEL SECURITY;


--
-- Name: mcp_connections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_connections (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    name character varying(120) NOT NULL,
    transport_type character varying(32) NOT NULL,
    server_url character varying(500) NOT NULL,
    allow_private_network boolean NOT NULL,
    discovered_tools_json json NOT NULL,
    status character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    vault_entry_id uuid,
    discovered_resources_json json DEFAULT '[]'::json NOT NULL,
    discovered_prompts_json json DEFAULT '[]'::json NOT NULL,
    tool_policies_json json DEFAULT '{}'::json NOT NULL,
    health_status character varying(32) DEFAULT 'healthy'::character varying NOT NULL,
    consecutive_failures integer DEFAULT 0 NOT NULL,
    circuit_state character varying(16) DEFAULT 'closed'::character varying NOT NULL,
    avg_latency_ms integer DEFAULT 0 NOT NULL,
    last_health_check_at timestamp with time zone,
    schema_version character varying(64) DEFAULT '1'::character varying NOT NULL,
    server_version character varying(64) DEFAULT ''::character varying NOT NULL
);

ALTER TABLE ONLY public.mcp_connections FORCE ROW LEVEL SECURITY;


--
-- Name: mcp_execution_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mcp_execution_logs (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    connection_id uuid NOT NULL,
    kind character varying(16) NOT NULL,
    target_name character varying(255) NOT NULL,
    input_summary text NOT NULL,
    output_summary text NOT NULL,
    status character varying(32) NOT NULL,
    latency_ms integer NOT NULL,
    error_message text NOT NULL,
    created_at timestamp with time zone NOT NULL,
    cost_inr double precision DEFAULT '0'::double precision NOT NULL
);

ALTER TABLE ONLY public.mcp_execution_logs FORCE ROW LEVEL SECURITY;


--
-- Name: messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.messages (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    role character varying(32) NOT NULL,
    content text NOT NULL,
    provider character varying(64),
    model character varying(120),
    input_tokens integer NOT NULL,
    output_tokens integer NOT NULL,
    latency_ms integer NOT NULL,
    metadata_json json,
    created_at timestamp with time zone NOT NULL,
    reply_to_message_id uuid
);

ALTER TABLE ONLY public.messages FORCE ROW LEVEL SECURITY;


--
-- Name: metered_invoices; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.metered_invoices (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    invoice_number character varying(48) NOT NULL,
    period_start timestamp with time zone NOT NULL,
    period_end timestamp with time zone NOT NULL,
    plan_name character varying(32) DEFAULT 'starter'::character varying NOT NULL,
    currency character varying(8) DEFAULT 'INR'::character varying NOT NULL,
    included_tokens integer DEFAULT 0 NOT NULL,
    total_tokens integer DEFAULT 0 NOT NULL,
    overage_tokens integer DEFAULT 0 NOT NULL,
    base_amount_inr double precision DEFAULT '0'::double precision NOT NULL,
    overage_amount_inr double precision DEFAULT '0'::double precision NOT NULL,
    tax_amount_inr double precision DEFAULT '0'::double precision NOT NULL,
    total_amount_inr double precision DEFAULT '0'::double precision NOT NULL,
    line_items_json json DEFAULT '[]'::json NOT NULL,
    status character varying(24) DEFAULT 'issued'::character varying NOT NULL,
    payment_ref character varying(120) DEFAULT ''::character varying NOT NULL,
    issued_at timestamp with time zone NOT NULL,
    paid_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.metered_invoices FORCE ROW LEVEL SECURITY;


--
-- Name: payment_gateway_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payment_gateway_configs (
    id uuid NOT NULL,
    scope character varying(16) DEFAULT 'tenant'::character varying NOT NULL,
    tenant_id uuid,
    provider character varying(32) NOT NULL,
    display_name character varying(120) NOT NULL,
    mode character varying(16) DEFAULT 'test'::character varying NOT NULL,
    is_default boolean DEFAULT false NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    vault_entry_id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    is_public boolean DEFAULT false NOT NULL
);

ALTER TABLE ONLY public.payment_gateway_configs FORCE ROW LEVEL SECURITY;


--
-- Name: payment_links; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payment_links (
    id uuid NOT NULL,
    short_code character varying(32) NOT NULL,
    scope character varying(16) DEFAULT 'tenant'::character varying NOT NULL,
    tenant_id uuid,
    purpose character varying(64) DEFAULT 'custom'::character varying NOT NULL,
    entity_type character varying(32) DEFAULT 'customer'::character varying NOT NULL,
    entity_id character varying(255) DEFAULT ''::character varying NOT NULL,
    payer_name character varying(255) DEFAULT ''::character varying NOT NULL,
    payer_email character varying(255) DEFAULT ''::character varying NOT NULL,
    payer_phone character varying(64) DEFAULT ''::character varying NOT NULL,
    amount_minor integer NOT NULL,
    currency character varying(8) DEFAULT 'INR'::character varying NOT NULL,
    description character varying(500) DEFAULT ''::character varying NOT NULL,
    default_gateway_id uuid,
    selected_gateway_id uuid,
    status character varying(32) DEFAULT 'pending'::character varying NOT NULL,
    created_by character varying(32) DEFAULT 'admin'::character varying NOT NULL,
    metadata_json json DEFAULT '{}'::json NOT NULL,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.payment_links FORCE ROW LEVEL SECURITY;


--
-- Name: payment_transactions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payment_transactions (
    id uuid NOT NULL,
    payment_link_id uuid NOT NULL,
    gateway_config_id uuid NOT NULL,
    provider character varying(32) NOT NULL,
    mode character varying(16) DEFAULT 'test'::character varying NOT NULL,
    provider_order_id character varying(255) DEFAULT ''::character varying NOT NULL,
    provider_payment_id character varying(255),
    amount_minor integer NOT NULL,
    currency character varying(8) DEFAULT 'INR'::character varying NOT NULL,
    status character varying(32) DEFAULT 'created'::character varying NOT NULL,
    raw_webhook_json json DEFAULT '{}'::json NOT NULL,
    paid_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: platform_default_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.platform_default_configs (
    id uuid NOT NULL,
    key character varying(64) NOT NULL,
    plan character varying(64) NOT NULL,
    is_unlimited boolean NOT NULL,
    monthly_token_limit integer NOT NULL,
    daily_token_limit integer NOT NULL,
    voice_minutes_limit integer NOT NULL,
    api_rpm_limit integer NOT NULL,
    max_agents integer NOT NULL,
    max_knowledge_bases integer NOT NULL,
    default_public_role character varying(64) NOT NULL,
    features_json json NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: platform_incidents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.platform_incidents (
    id uuid NOT NULL,
    tenant_id uuid,
    source character varying(32) NOT NULL,
    severity character varying(16) NOT NULL,
    fingerprint character varying(128) NOT NULL,
    title character varying(255) NOT NULL,
    detail text NOT NULL,
    target_page character varying(64) NOT NULL,
    occurrence_count integer NOT NULL,
    status character varying(16) NOT NULL,
    first_seen_at timestamp with time zone NOT NULL,
    last_seen_at timestamp with time zone NOT NULL,
    resolved_at timestamp with time zone,
    error_code character varying(64) DEFAULT ''::character varying NOT NULL,
    repro_json json,
    diagnosis_json json,
    fix_options_json json,
    fix_state character varying(32) DEFAULT 'detected'::character varying NOT NULL,
    verified_at timestamp with time zone,
    fixed_by character varying(24) DEFAULT ''::character varying NOT NULL
);

ALTER TABLE ONLY public.platform_incidents FORCE ROW LEVEL SECURITY;


--
-- Name: quotation_line_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.quotation_line_items (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    quotation_id uuid NOT NULL,
    catalog_item_id uuid,
    sku_code character varying(64) DEFAULT ''::character varying NOT NULL,
    title character varying(255) NOT NULL,
    qty double precision DEFAULT '1'::double precision NOT NULL,
    unit character varying(32) DEFAULT 'unit'::character varying NOT NULL,
    unit_price_minor integer DEFAULT 0 NOT NULL,
    discount_minor integer DEFAULT 0 NOT NULL,
    tax_rate_bps integer DEFAULT 0 NOT NULL,
    tax_minor integer DEFAULT 0 NOT NULL,
    line_total_minor integer DEFAULT 0 NOT NULL,
    attributes_json json DEFAULT '{}'::json NOT NULL
);

ALTER TABLE ONLY public.quotation_line_items FORCE ROW LEVEL SECURITY;


--
-- Name: quotations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.quotations (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    lead_record_id uuid,
    customer_profile_id uuid,
    quote_number character varying(64) NOT NULL,
    version integer DEFAULT 1 NOT NULL,
    superseded_by_id uuid,
    domain_adapter character varying(32) DEFAULT 'general'::character varying NOT NULL,
    status character varying(32) DEFAULT 'draft'::character varying NOT NULL,
    customer_name character varying(255) DEFAULT ''::character varying NOT NULL,
    customer_email character varying(255) DEFAULT ''::character varying NOT NULL,
    customer_phone character varying(64) DEFAULT ''::character varying NOT NULL,
    buyer_state character varying(64) DEFAULT ''::character varying NOT NULL,
    seller_state character varying(64) DEFAULT ''::character varying NOT NULL,
    currency character varying(8) DEFAULT 'INR'::character varying NOT NULL,
    subtotal_minor integer DEFAULT 0 NOT NULL,
    discount_minor integer DEFAULT 0 NOT NULL,
    tax_minor integer DEFAULT 0 NOT NULL,
    tax_breakup_json json DEFAULT '{}'::json NOT NULL,
    total_minor integer DEFAULT 0 NOT NULL,
    advance_due_minor integer DEFAULT 0 NOT NULL,
    valid_until timestamp with time zone,
    terms_text text DEFAULT ''::text NOT NULL,
    pdf_file_id uuid,
    payment_link_id uuid,
    sent_channels_json json DEFAULT '[]'::json NOT NULL,
    metadata_json json DEFAULT '{}'::json NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.quotations FORCE ROW LEVEL SECURITY;


--
-- Name: secret_vault_entries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.secret_vault_entries (
    id uuid NOT NULL,
    tenant_id uuid,
    scope character varying(32) NOT NULL,
    name character varying(120) NOT NULL,
    encrypted_blob text NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.secret_vault_entries FORCE ROW LEVEL SECURITY;


--
-- Name: setup_actions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.setup_actions (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    plan_id uuid NOT NULL,
    key character varying(120) NOT NULL,
    type character varying(64) NOT NULL,
    layer character varying(32) NOT NULL,
    title character varying(200) NOT NULL,
    why text NOT NULL,
    effect_class character varying(32) NOT NULL,
    reversibility character varying(24) NOT NULL,
    risk character varying(24) NOT NULL,
    status character varying(24) NOT NULL,
    attempts integer NOT NULL,
    next_retry_at timestamp with time zone,
    idempotency_key character varying(128) NOT NULL,
    depends_on_json json NOT NULL,
    payload_json json NOT NULL,
    applied_json json,
    undo_json json,
    compensation_json json,
    error_code character varying(64) NOT NULL,
    error_message text NOT NULL,
    applied_by_user_id uuid,
    applied_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: setup_plans; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.setup_plans (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    blueprint_id uuid NOT NULL,
    version integer NOT NULL,
    parent_plan_id uuid,
    base_blueprint_version integer NOT NULL,
    status character varying(32) NOT NULL,
    mode character varying(24) NOT NULL,
    revision integer NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);


--
-- Name: setup_questions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.setup_questions (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    plan_id uuid NOT NULL,
    key character varying(120) NOT NULL,
    kind character varying(24) NOT NULL,
    text text NOT NULL,
    options_json json,
    affects_actions_json json NOT NULL,
    priority integer NOT NULL,
    answer_json json,
    status character varying(24) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    answered_at timestamp with time zone
);


--
-- Name: social_channel_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.social_channel_configs (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    platform character varying(32) NOT NULL,
    account_name character varying(160) DEFAULT ''::character varying NOT NULL,
    account_external_id character varying(160) DEFAULT ''::character varying NOT NULL,
    page_url character varying(500) DEFAULT ''::character varying NOT NULL,
    vault_secret_id uuid,
    status character varying(24) DEFAULT 'connected'::character varying NOT NULL,
    metadata_json json DEFAULT '{}'::json NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: tenant_api_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_api_keys (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    name character varying(120) NOT NULL,
    key_prefix character varying(24) NOT NULL,
    key_hash character varying(128) NOT NULL,
    role_scope character varying(32) DEFAULT 'operator'::character varying NOT NULL,
    scopes_json json DEFAULT '["mcp:read"]'::json NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    last_used_at timestamp with time zone,
    expires_at timestamp with time zone,
    created_by_user_id uuid,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.tenant_api_keys FORCE ROW LEVEL SECURITY;


--
-- Name: tenant_control_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_control_configs (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    is_unlimited boolean NOT NULL,
    daily_token_limit integer NOT NULL,
    max_agents integer NOT NULL,
    max_knowledge_bases integer NOT NULL,
    default_public_role character varying(64) NOT NULL,
    features_json json NOT NULL,
    admin_notes text NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.tenant_control_configs FORCE ROW LEVEL SECURITY;


--
-- Name: tenant_email_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_email_configs (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    label character varying(120) NOT NULL,
    provider character varying(32) NOT NULL,
    from_name character varying(120) NOT NULL,
    from_email character varying(255) NOT NULL,
    reply_to_email character varying(255) NOT NULL,
    smtp_host character varying(255) NOT NULL,
    smtp_port integer NOT NULL,
    smtp_username character varying(255) NOT NULL,
    use_tls boolean NOT NULL,
    vault_entry_id uuid,
    admin_alert_emails_json json NOT NULL,
    is_active boolean NOT NULL,
    is_default boolean NOT NULL,
    verification_status character varying(24) NOT NULL,
    last_error text NOT NULL,
    last_tested_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.tenant_email_configs FORCE ROW LEVEL SECURITY;


--
-- Name: tenant_memberships; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_memberships (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    user_id uuid NOT NULL,
    role character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    allowed_menus_json json DEFAULT '["*"]'::json NOT NULL,
    menu_permissions_json json DEFAULT '{}'::json NOT NULL
);

ALTER TABLE ONLY public.tenant_memberships FORCE ROW LEVEL SECURITY;


--
-- Name: tenant_plugins; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_plugins (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    plugin_id character varying(120) NOT NULL,
    is_enabled boolean NOT NULL,
    config_json json NOT NULL,
    vault_entry_id uuid,
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.tenant_plugins FORCE ROW LEVEL SECURITY;


--
-- Name: tenant_roles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_roles (
    id uuid NOT NULL,
    tenant_id uuid,
    role_key character varying(64) NOT NULL,
    display_name character varying(120) NOT NULL,
    industry character varying(64) DEFAULT 'general'::character varying NOT NULL,
    description character varying(500) DEFAULT ''::character varying NOT NULL,
    created_at timestamp with time zone NOT NULL,
    role_scope character varying(24) DEFAULT 'audience'::character varying NOT NULL,
    is_default_public boolean DEFAULT false NOT NULL,
    is_system boolean DEFAULT false NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    template_public boolean DEFAULT false NOT NULL,
    menu_permissions_json json DEFAULT '{}'::json NOT NULL,
    limits_json json DEFAULT '{}'::json NOT NULL,
    source_template_id uuid
);

ALTER TABLE ONLY public.tenant_roles FORCE ROW LEVEL SECURITY;


--
-- Name: tenant_setup_locks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_setup_locks (
    tenant_id uuid NOT NULL,
    plan_id uuid NOT NULL,
    holder character varying(120) NOT NULL,
    lease_expires_at timestamp with time zone NOT NULL,
    acquired_at timestamp with time zone NOT NULL
);


--
-- Name: tenant_usage_quotas; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_usage_quotas (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    plan character varying(64) NOT NULL,
    monthly_token_limit integer NOT NULL,
    tokens_used integer NOT NULL,
    voice_minutes_limit integer NOT NULL,
    voice_minutes_used integer NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    api_rpm_limit integer DEFAULT 120 NOT NULL
);

ALTER TABLE ONLY public.tenant_usage_quotas FORCE ROW LEVEL SECURITY;


--
-- Name: tenants; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenants (
    id uuid NOT NULL,
    name character varying(255) NOT NULL,
    slug character varying(120) NOT NULL,
    status character varying(32) NOT NULL,
    plan character varying(64) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    brand_color character varying(32) DEFAULT '#4f46e5'::character varying NOT NULL,
    brand_logo_url character varying(500) DEFAULT ''::character varying NOT NULL,
    custom_domain character varying(255) DEFAULT ''::character varying NOT NULL,
    blocked_until timestamp with time zone,
    allowed_ips_json json DEFAULT '[]'::json NOT NULL,
    blocked_ips_json json DEFAULT '[]'::json NOT NULL,
    superadmin_allowed_ips_json json DEFAULT '[]'::json NOT NULL,
    superadmin_blocked_ips_json json DEFAULT '[]'::json NOT NULL,
    industry character varying(64) DEFAULT 'general'::character varying NOT NULL,
    timezone character varying(64) DEFAULT 'Asia/Kolkata'::character varying NOT NULL,
    language character varying(32) DEFAULT 'en'::character varying NOT NULL,
    description text DEFAULT ''::text NOT NULL,
    onboarding_completed boolean DEFAULT false NOT NULL,
    automation_level character varying(24) DEFAULT 'copilot'::character varying NOT NULL,
    ui_mode character varying(24) DEFAULT 'simple'::character varying NOT NULL,
    autopilot_budget_inr double precision DEFAULT '50'::double precision NOT NULL
);


--
-- Name: tool_executions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tool_executions (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid,
    conversation_id uuid,
    tool_id uuid NOT NULL,
    tool_name character varying(120) NOT NULL,
    arguments_json json,
    status character varying(32) NOT NULL,
    response_summary text NOT NULL,
    latency_ms integer NOT NULL,
    created_at timestamp with time zone NOT NULL,
    selection_reason character varying(255) DEFAULT ''::character varying NOT NULL,
    failure_class character varying(64) DEFAULT ''::character varying NOT NULL
);

ALTER TABLE ONLY public.tool_executions FORCE ROW LEVEL SECURITY;


--
-- Name: tool_idempotency_records; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tool_idempotency_records (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    tool_id uuid NOT NULL,
    idempotency_key character varying(255) NOT NULL,
    request_hash character varying(64) NOT NULL,
    status character varying(24) NOT NULL,
    http_status integer,
    response_json json,
    expires_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.tool_idempotency_records FORCE ROW LEVEL SECURITY;


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    id uuid NOT NULL,
    email character varying(255) NOT NULL,
    password_hash character varying(255) NOT NULL,
    full_name character varying(255) NOT NULL,
    is_active boolean NOT NULL,
    is_superadmin boolean NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    email_verified boolean DEFAULT false NOT NULL,
    must_rotate_password boolean DEFAULT false NOT NULL,
    mfa_enabled boolean DEFAULT false NOT NULL,
    mfa_secret_encrypted text DEFAULT ''::text NOT NULL
);


--
-- Name: voice_call_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.voice_call_events (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    call_id uuid NOT NULL,
    event_type character varying(32) NOT NULL,
    speaker character varying(16) DEFAULT 'caller'::character varying NOT NULL,
    transcript text DEFAULT ''::text NOT NULL,
    metadata_json json DEFAULT '{}'::json NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: voice_calls; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.voice_calls (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    voice_channel_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    conversation_id uuid,
    room_name character varying(255) NOT NULL,
    caller_number character varying(64) NOT NULL,
    direction character varying(16) NOT NULL,
    status character varying(32) NOT NULL,
    duration_seconds integer NOT NULL,
    recording_url character varying(500),
    transcript_summary text NOT NULL,
    started_at timestamp with time zone NOT NULL,
    ended_at timestamp with time zone
);

ALTER TABLE ONLY public.voice_calls FORCE ROW LEVEL SECURITY;


--
-- Name: voice_channels; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.voice_channels (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    provider character varying(32) NOT NULL,
    livekit_url character varying(500) NOT NULL,
    sip_trunk_uri character varying(500) NOT NULL,
    phone_did character varying(64),
    stt_provider character varying(64) NOT NULL,
    tts_provider character varying(64) NOT NULL,
    voice_id character varying(120) NOT NULL,
    vault_entry_id uuid NOT NULL,
    status character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.voice_channels FORCE ROW LEVEL SECURITY;


--
-- Name: wallet_accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.wallet_accounts (
    id uuid NOT NULL,
    tenant_id uuid,
    owner_type character varying(32) NOT NULL,
    owner_id character varying(255) NOT NULL,
    currency character varying(8) DEFAULT 'INR'::character varying NOT NULL,
    balance_minor integer DEFAULT 0 NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.wallet_accounts FORCE ROW LEVEL SECURITY;


--
-- Name: wallet_ledger; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.wallet_ledger (
    id uuid NOT NULL,
    wallet_id uuid NOT NULL,
    entry_type character varying(16) NOT NULL,
    amount_minor integer NOT NULL,
    purpose character varying(64) DEFAULT 'wallet_recharge'::character varying NOT NULL,
    reference_id character varying(255) DEFAULT ''::character varying NOT NULL,
    description character varying(500) DEFAULT ''::character varying NOT NULL,
    created_at timestamp with time zone NOT NULL
);


--
-- Name: whatsapp_channels; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.whatsapp_channels (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    agent_id uuid NOT NULL,
    waba_id character varying(120) NOT NULL,
    phone_number_id character varying(120) NOT NULL,
    display_phone_number character varying(64) NOT NULL,
    verify_token character varying(120) NOT NULL,
    vault_entry_id uuid NOT NULL,
    status character varying(32) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.whatsapp_channels FORCE ROW LEVEL SECURITY;


--
-- Name: whatsapp_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.whatsapp_sessions (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    channel_id uuid NOT NULL,
    customer_wa_id character varying(64) NOT NULL,
    last_inbound_at timestamp with time zone,
    last_outbound_at timestamp with time zone
);

ALTER TABLE ONLY public.whatsapp_sessions FORCE ROW LEVEL SECURITY;


--
-- Name: whatsapp_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.whatsapp_templates (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    channel_id uuid NOT NULL,
    name character varying(120) NOT NULL,
    category character varying(32) NOT NULL,
    language character varying(16) NOT NULL,
    body_text text NOT NULL,
    components_json json NOT NULL,
    status character varying(32) NOT NULL,
    meta_template_id character varying(120),
    created_at timestamp with time zone NOT NULL
);

ALTER TABLE ONLY public.whatsapp_templates FORCE ROW LEVEL SECURITY;


--
-- Name: agent_delegation_rules agent_delegation_rules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_delegation_rules
    ADD CONSTRAINT agent_delegation_rules_pkey PRIMARY KEY (id);


--
-- Name: agent_execution_runs agent_execution_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_execution_runs
    ADD CONSTRAINT agent_execution_runs_pkey PRIMARY KEY (id);


--
-- Name: agent_execution_steps agent_execution_steps_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_execution_steps
    ADD CONSTRAINT agent_execution_steps_pkey PRIMARY KEY (id);


--
-- Name: agent_knowledge_bases agent_knowledge_bases_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_knowledge_bases
    ADD CONSTRAINT agent_knowledge_bases_pkey PRIMARY KEY (id);


--
-- Name: agent_routines agent_routines_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_routines
    ADD CONSTRAINT agent_routines_pkey PRIMARY KEY (id);


--
-- Name: agent_run_logs agent_run_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_run_logs
    ADD CONSTRAINT agent_run_logs_pkey PRIMARY KEY (id);


--
-- Name: agent_schedule_configs agent_schedule_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_schedule_configs
    ADD CONSTRAINT agent_schedule_configs_pkey PRIMARY KEY (id);


--
-- Name: agent_tools agent_tools_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_tools
    ADD CONSTRAINT agent_tools_pkey PRIMARY KEY (id);


--
-- Name: agent_versions agent_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_versions
    ADD CONSTRAINT agent_versions_pkey PRIMARY KEY (id);


--
-- Name: agents agents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agents
    ADD CONSTRAINT agents_pkey PRIMARY KEY (id);


--
-- Name: ai_model_configs ai_model_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_model_configs
    ADD CONSTRAINT ai_model_configs_pkey PRIMARY KEY (id);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: api_connections api_connections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_connections
    ADD CONSTRAINT api_connections_pkey PRIMARY KEY (id);


--
-- Name: api_request_logs api_request_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_request_logs
    ADD CONSTRAINT api_request_logs_pkey PRIMARY KEY (id);


--
-- Name: api_tools api_tools_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_tools
    ADD CONSTRAINT api_tools_pkey PRIMARY KEY (id);


--
-- Name: approval_requests approval_requests_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approval_requests
    ADD CONSTRAINT approval_requests_idempotency_key_key UNIQUE (idempotency_key);


--
-- Name: approval_requests approval_requests_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approval_requests
    ADD CONSTRAINT approval_requests_pkey PRIMARY KEY (id);


--
-- Name: audit_logs audit_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);


--
-- Name: broadcast_campaigns broadcast_campaigns_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.broadcast_campaigns
    ADD CONSTRAINT broadcast_campaigns_pkey PRIMARY KEY (id);


--
-- Name: broadcast_offers broadcast_offers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.broadcast_offers
    ADD CONSTRAINT broadcast_offers_pkey PRIMARY KEY (id);


--
-- Name: business_blueprints business_blueprints_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_blueprints
    ADD CONSTRAINT business_blueprints_pkey PRIMARY KEY (id);


--
-- Name: business_invoices business_invoices_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_invoices
    ADD CONSTRAINT business_invoices_pkey PRIMARY KEY (id);


--
-- Name: business_rules business_rules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_rules
    ADD CONSTRAINT business_rules_pkey PRIMARY KEY (id);


--
-- Name: capability_matrix capability_matrix_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capability_matrix
    ADD CONSTRAINT capability_matrix_pkey PRIMARY KEY (id);


--
-- Name: catalog_items catalog_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.catalog_items
    ADD CONSTRAINT catalog_items_pkey PRIMARY KEY (id);


--
-- Name: channel_outbox channel_outbox_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.channel_outbox
    ADD CONSTRAINT channel_outbox_pkey PRIMARY KEY (id);


--
-- Name: contacts contacts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT contacts_pkey PRIMARY KEY (id);


--
-- Name: conversation_feedback conversation_feedback_conversation_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_feedback
    ADD CONSTRAINT conversation_feedback_conversation_id_key UNIQUE (conversation_id);


--
-- Name: conversation_feedback conversation_feedback_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_feedback
    ADD CONSTRAINT conversation_feedback_pkey PRIMARY KEY (id);


--
-- Name: conversations conversations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_pkey PRIMARY KEY (id);


--
-- Name: cost_ledger_entries cost_ledger_entries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cost_ledger_entries
    ADD CONSTRAINT cost_ledger_entries_pkey PRIMARY KEY (id);


--
-- Name: customer_profiles customer_profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_profiles
    ADD CONSTRAINT customer_profiles_pkey PRIMARY KEY (id);


--
-- Name: document_chunks document_chunks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_chunks
    ADD CONSTRAINT document_chunks_pkey PRIMARY KEY (id);


--
-- Name: documents documents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_pkey PRIMARY KEY (id);


--
-- Name: email_delivery_logs email_delivery_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_delivery_logs
    ADD CONSTRAINT email_delivery_logs_pkey PRIMARY KEY (id);


--
-- Name: email_drafts email_drafts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_drafts
    ADD CONSTRAINT email_drafts_pkey PRIMARY KEY (id);


--
-- Name: eval_suites eval_suites_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.eval_suites
    ADD CONSTRAINT eval_suites_pkey PRIMARY KEY (id);


--
-- Name: flow_runs flow_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.flow_runs
    ADD CONSTRAINT flow_runs_pkey PRIMARY KEY (id);


--
-- Name: flows flows_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.flows
    ADD CONSTRAINT flows_pkey PRIMARY KEY (id);


--
-- Name: generated_files generated_files_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.generated_files
    ADD CONSTRAINT generated_files_pkey PRIMARY KEY (id);


--
-- Name: growth_campaign_links growth_campaign_links_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.growth_campaign_links
    ADD CONSTRAINT growth_campaign_links_pkey PRIMARY KEY (id);


--
-- Name: growth_campaign_links growth_campaign_links_short_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.growth_campaign_links
    ADD CONSTRAINT growth_campaign_links_short_code_key UNIQUE (short_code);


--
-- Name: ingestion_jobs ingestion_jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingestion_jobs
    ADD CONSTRAINT ingestion_jobs_pkey PRIMARY KEY (id);


--
-- Name: knowledge_bases knowledge_bases_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.knowledge_bases
    ADD CONSTRAINT knowledge_bases_pkey PRIMARY KEY (id);


--
-- Name: knowledge_gaps knowledge_gaps_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.knowledge_gaps
    ADD CONSTRAINT knowledge_gaps_pkey PRIMARY KEY (id);


--
-- Name: lead_records lead_records_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_records
    ADD CONSTRAINT lead_records_pkey PRIMARY KEY (id);


--
-- Name: login_logs login_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.login_logs
    ADD CONSTRAINT login_logs_pkey PRIMARY KEY (id);


--
-- Name: mcp_connections mcp_connections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_connections
    ADD CONSTRAINT mcp_connections_pkey PRIMARY KEY (id);


--
-- Name: mcp_execution_logs mcp_execution_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_execution_logs
    ADD CONSTRAINT mcp_execution_logs_pkey PRIMARY KEY (id);


--
-- Name: messages messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_pkey PRIMARY KEY (id);


--
-- Name: metered_invoices metered_invoices_invoice_number_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.metered_invoices
    ADD CONSTRAINT metered_invoices_invoice_number_key UNIQUE (invoice_number);


--
-- Name: metered_invoices metered_invoices_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.metered_invoices
    ADD CONSTRAINT metered_invoices_pkey PRIMARY KEY (id);


--
-- Name: payment_gateway_configs payment_gateway_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_gateway_configs
    ADD CONSTRAINT payment_gateway_configs_pkey PRIMARY KEY (id);


--
-- Name: payment_links payment_links_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_links
    ADD CONSTRAINT payment_links_pkey PRIMARY KEY (id);


--
-- Name: payment_links payment_links_short_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_links
    ADD CONSTRAINT payment_links_short_code_key UNIQUE (short_code);


--
-- Name: payment_transactions payment_transactions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_transactions
    ADD CONSTRAINT payment_transactions_pkey PRIMARY KEY (id);


--
-- Name: payment_transactions payment_transactions_provider_payment_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_transactions
    ADD CONSTRAINT payment_transactions_provider_payment_id_key UNIQUE (provider_payment_id);


--
-- Name: platform_default_configs platform_default_configs_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_default_configs
    ADD CONSTRAINT platform_default_configs_key_key UNIQUE (key);


--
-- Name: platform_default_configs platform_default_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_default_configs
    ADD CONSTRAINT platform_default_configs_pkey PRIMARY KEY (id);


--
-- Name: platform_incidents platform_incidents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_incidents
    ADD CONSTRAINT platform_incidents_pkey PRIMARY KEY (id);


--
-- Name: quotation_line_items quotation_line_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotation_line_items
    ADD CONSTRAINT quotation_line_items_pkey PRIMARY KEY (id);


--
-- Name: quotations quotations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_pkey PRIMARY KEY (id);


--
-- Name: secret_vault_entries secret_vault_entries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.secret_vault_entries
    ADD CONSTRAINT secret_vault_entries_pkey PRIMARY KEY (id);


--
-- Name: setup_actions setup_actions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_actions
    ADD CONSTRAINT setup_actions_pkey PRIMARY KEY (id);


--
-- Name: setup_plans setup_plans_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_plans
    ADD CONSTRAINT setup_plans_pkey PRIMARY KEY (id);


--
-- Name: setup_questions setup_questions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_questions
    ADD CONSTRAINT setup_questions_pkey PRIMARY KEY (id);


--
-- Name: social_channel_configs social_channel_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_channel_configs
    ADD CONSTRAINT social_channel_configs_pkey PRIMARY KEY (id);


--
-- Name: tenant_api_keys tenant_api_keys_key_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_api_keys
    ADD CONSTRAINT tenant_api_keys_key_hash_key UNIQUE (key_hash);


--
-- Name: tenant_api_keys tenant_api_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_api_keys
    ADD CONSTRAINT tenant_api_keys_pkey PRIMARY KEY (id);


--
-- Name: tenant_control_configs tenant_control_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_control_configs
    ADD CONSTRAINT tenant_control_configs_pkey PRIMARY KEY (id);


--
-- Name: tenant_email_configs tenant_email_configs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_email_configs
    ADD CONSTRAINT tenant_email_configs_pkey PRIMARY KEY (id);


--
-- Name: tenant_memberships tenant_memberships_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_memberships
    ADD CONSTRAINT tenant_memberships_pkey PRIMARY KEY (id);


--
-- Name: tenant_plugins tenant_plugins_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_plugins
    ADD CONSTRAINT tenant_plugins_pkey PRIMARY KEY (id);


--
-- Name: tenant_roles tenant_roles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_roles
    ADD CONSTRAINT tenant_roles_pkey PRIMARY KEY (id);


--
-- Name: tenant_setup_locks tenant_setup_locks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_setup_locks
    ADD CONSTRAINT tenant_setup_locks_pkey PRIMARY KEY (tenant_id);


--
-- Name: tenant_usage_quotas tenant_usage_quotas_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_usage_quotas
    ADD CONSTRAINT tenant_usage_quotas_pkey PRIMARY KEY (id);


--
-- Name: tenant_usage_quotas tenant_usage_quotas_tenant_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_usage_quotas
    ADD CONSTRAINT tenant_usage_quotas_tenant_id_key UNIQUE (tenant_id);


--
-- Name: tenants tenants_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenants
    ADD CONSTRAINT tenants_pkey PRIMARY KEY (id);


--
-- Name: tool_executions tool_executions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_executions
    ADD CONSTRAINT tool_executions_pkey PRIMARY KEY (id);


--
-- Name: tool_idempotency_records tool_idempotency_records_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_idempotency_records
    ADD CONSTRAINT tool_idempotency_records_pkey PRIMARY KEY (id);


--
-- Name: agent_knowledge_bases uq_agent_kb; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_knowledge_bases
    ADD CONSTRAINT uq_agent_kb UNIQUE (agent_id, knowledge_base_id);


--
-- Name: agent_tools uq_agent_tool; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_tools
    ADD CONSTRAINT uq_agent_tool UNIQUE (agent_id, tool_id);


--
-- Name: agent_versions uq_agent_version_num; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_versions
    ADD CONSTRAINT uq_agent_version_num UNIQUE (agent_id, version);


--
-- Name: business_invoices uq_business_invoice_tenant_num; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_invoices
    ADD CONSTRAINT uq_business_invoice_tenant_num UNIQUE (tenant_id, invoice_number);


--
-- Name: catalog_items uq_catalog_tenant_sku; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.catalog_items
    ADD CONSTRAINT uq_catalog_tenant_sku UNIQUE (tenant_id, sku_code);


--
-- Name: contacts uq_contact_tenant_ch_ext; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT uq_contact_tenant_ch_ext UNIQUE (tenant_id, channel, external_id);


--
-- Name: customer_profiles uq_customer_tenant_ext; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_profiles
    ADD CONSTRAINT uq_customer_tenant_ext UNIQUE (tenant_id, external_user_id);


--
-- Name: setup_actions uq_plan_action_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_actions
    ADD CONSTRAINT uq_plan_action_key UNIQUE (plan_id, key);


--
-- Name: quotations uq_quotation_tenant_num; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT uq_quotation_tenant_num UNIQUE (tenant_id, quote_number);


--
-- Name: agents uq_tenant_agent_slug; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agents
    ADD CONSTRAINT uq_tenant_agent_slug UNIQUE (tenant_id, slug);


--
-- Name: business_blueprints uq_tenant_blueprint_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_blueprints
    ADD CONSTRAINT uq_tenant_blueprint_version UNIQUE (tenant_id, version);


--
-- Name: capability_matrix uq_tenant_capability_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capability_matrix
    ADD CONSTRAINT uq_tenant_capability_key UNIQUE (tenant_id, capability_key);


--
-- Name: tenant_plugins uq_tenant_plugin; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_plugins
    ADD CONSTRAINT uq_tenant_plugin UNIQUE (tenant_id, plugin_id);


--
-- Name: tenant_roles uq_tenant_role_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_roles
    ADD CONSTRAINT uq_tenant_role_key UNIQUE (tenant_id, role_key);


--
-- Name: api_tools uq_tenant_tool_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_tools
    ADD CONSTRAINT uq_tenant_tool_name UNIQUE (tenant_id, name);


--
-- Name: tenant_memberships uq_tenant_user; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_memberships
    ADD CONSTRAINT uq_tenant_user UNIQUE (tenant_id, user_id);


--
-- Name: tool_idempotency_records uq_tool_idem_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_idempotency_records
    ADD CONSTRAINT uq_tool_idem_key UNIQUE (tenant_id, tool_id, idempotency_key);


--
-- Name: secret_vault_entries uq_vault_tenant_scope_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.secret_vault_entries
    ADD CONSTRAINT uq_vault_tenant_scope_name UNIQUE (tenant_id, scope, name);


--
-- Name: whatsapp_sessions uq_wa_channel_customer; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_sessions
    ADD CONSTRAINT uq_wa_channel_customer UNIQUE (channel_id, customer_wa_id);


--
-- Name: whatsapp_templates uq_wa_tpl_channel_name_lang; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_templates
    ADD CONSTRAINT uq_wa_tpl_channel_name_lang UNIQUE (channel_id, name, language);


--
-- Name: wallet_accounts uq_wallet_owner; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.wallet_accounts
    ADD CONSTRAINT uq_wallet_owner UNIQUE (tenant_id, owner_type, owner_id, currency);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: voice_call_events voice_call_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_call_events
    ADD CONSTRAINT voice_call_events_pkey PRIMARY KEY (id);


--
-- Name: voice_calls voice_calls_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_calls
    ADD CONSTRAINT voice_calls_pkey PRIMARY KEY (id);


--
-- Name: voice_channels voice_channels_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_channels
    ADD CONSTRAINT voice_channels_pkey PRIMARY KEY (id);


--
-- Name: wallet_accounts wallet_accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.wallet_accounts
    ADD CONSTRAINT wallet_accounts_pkey PRIMARY KEY (id);


--
-- Name: wallet_ledger wallet_ledger_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.wallet_ledger
    ADD CONSTRAINT wallet_ledger_pkey PRIMARY KEY (id);


--
-- Name: whatsapp_channels whatsapp_channels_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_channels
    ADD CONSTRAINT whatsapp_channels_pkey PRIMARY KEY (id);


--
-- Name: whatsapp_sessions whatsapp_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_sessions
    ADD CONSTRAINT whatsapp_sessions_pkey PRIMARY KEY (id);


--
-- Name: whatsapp_templates whatsapp_templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_templates
    ADD CONSTRAINT whatsapp_templates_pkey PRIMARY KEY (id);


--
-- Name: ix_agent_delegation_rules_source_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_delegation_rules_source_agent_id ON public.agent_delegation_rules USING btree (source_agent_id);


--
-- Name: ix_agent_delegation_rules_target_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_delegation_rules_target_agent_id ON public.agent_delegation_rules USING btree (target_agent_id);


--
-- Name: ix_agent_delegation_rules_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_delegation_rules_tenant_id ON public.agent_delegation_rules USING btree (tenant_id);


--
-- Name: ix_agent_execution_runs_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_execution_runs_agent_id ON public.agent_execution_runs USING btree (agent_id);


--
-- Name: ix_agent_execution_runs_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_execution_runs_conversation_id ON public.agent_execution_runs USING btree (conversation_id);


--
-- Name: ix_agent_execution_runs_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_execution_runs_status ON public.agent_execution_runs USING btree (status);


--
-- Name: ix_agent_execution_runs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_execution_runs_tenant_id ON public.agent_execution_runs USING btree (tenant_id);


--
-- Name: ix_agent_execution_steps_run_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_execution_steps_run_id ON public.agent_execution_steps USING btree (run_id);


--
-- Name: ix_agent_execution_steps_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_execution_steps_tenant_id ON public.agent_execution_steps USING btree (tenant_id);


--
-- Name: ix_agent_knowledge_bases_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_knowledge_bases_agent_id ON public.agent_knowledge_bases USING btree (agent_id);


--
-- Name: ix_agent_knowledge_bases_knowledge_base_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_knowledge_bases_knowledge_base_id ON public.agent_knowledge_bases USING btree (knowledge_base_id);


--
-- Name: ix_agent_knowledge_bases_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_knowledge_bases_tenant_id ON public.agent_knowledge_bases USING btree (tenant_id);


--
-- Name: ix_agent_routines_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_routines_agent_id ON public.agent_routines USING btree (agent_id);


--
-- Name: ix_agent_routines_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_routines_tenant_id ON public.agent_routines USING btree (tenant_id);


--
-- Name: ix_agent_run_logs_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_run_logs_agent_id ON public.agent_run_logs USING btree (agent_id);


--
-- Name: ix_agent_run_logs_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_run_logs_created_at ON public.agent_run_logs USING btree (created_at);


--
-- Name: ix_agent_run_logs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_run_logs_tenant_id ON public.agent_run_logs USING btree (tenant_id);


--
-- Name: ix_agent_schedule_configs_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_agent_schedule_configs_agent_id ON public.agent_schedule_configs USING btree (agent_id);


--
-- Name: ix_agent_schedule_configs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_schedule_configs_tenant_id ON public.agent_schedule_configs USING btree (tenant_id);


--
-- Name: ix_agent_tools_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_tools_agent_id ON public.agent_tools USING btree (agent_id);


--
-- Name: ix_agent_tools_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_tools_tenant_id ON public.agent_tools USING btree (tenant_id);


--
-- Name: ix_agent_tools_tool_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_tools_tool_id ON public.agent_tools USING btree (tool_id);


--
-- Name: ix_agent_versions_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_versions_agent_id ON public.agent_versions USING btree (agent_id);


--
-- Name: ix_agent_versions_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_versions_status ON public.agent_versions USING btree (status);


--
-- Name: ix_agent_versions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_versions_tenant_id ON public.agent_versions USING btree (tenant_id);


--
-- Name: ix_agents_public_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_agents_public_slug ON public.agents USING btree (public_slug);


--
-- Name: ix_agents_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agents_tenant_id ON public.agents USING btree (tenant_id);


--
-- Name: ix_ai_model_configs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_model_configs_tenant_id ON public.ai_model_configs USING btree (tenant_id);


--
-- Name: ix_api_connections_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_connections_tenant_id ON public.api_connections USING btree (tenant_id);


--
-- Name: ix_api_request_logs_actor_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_request_logs_actor_user_id ON public.api_request_logs USING btree (actor_user_id);


--
-- Name: ix_api_request_logs_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_request_logs_created_at ON public.api_request_logs USING btree (created_at);


--
-- Name: ix_api_request_logs_ip_address; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_request_logs_ip_address ON public.api_request_logs USING btree (ip_address);


--
-- Name: ix_api_request_logs_method; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_request_logs_method ON public.api_request_logs USING btree (method);


--
-- Name: ix_api_request_logs_path; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_request_logs_path ON public.api_request_logs USING btree (path);


--
-- Name: ix_api_request_logs_status_code; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_request_logs_status_code ON public.api_request_logs USING btree (status_code);


--
-- Name: ix_api_request_logs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_request_logs_tenant_id ON public.api_request_logs USING btree (tenant_id);


--
-- Name: ix_api_tools_audience_role; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_tools_audience_role ON public.api_tools USING btree (audience_role);


--
-- Name: ix_api_tools_connection_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_tools_connection_id ON public.api_tools USING btree (connection_id);


--
-- Name: ix_api_tools_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_api_tools_tenant_id ON public.api_tools USING btree (tenant_id);


--
-- Name: ix_approval_requests_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_approval_requests_agent_id ON public.approval_requests USING btree (agent_id);


--
-- Name: ix_approval_requests_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_approval_requests_conversation_id ON public.approval_requests USING btree (conversation_id);


--
-- Name: ix_approval_requests_flow_run_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_approval_requests_flow_run_id ON public.approval_requests USING btree (flow_run_id);


--
-- Name: ix_approval_requests_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_approval_requests_tenant_id ON public.approval_requests USING btree (tenant_id);


--
-- Name: ix_audit_logs_action; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_action ON public.audit_logs USING btree (action);


--
-- Name: ix_audit_logs_actor_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_actor_user_id ON public.audit_logs USING btree (actor_user_id);


--
-- Name: ix_audit_logs_tenant_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_tenant_created ON public.audit_logs USING btree (tenant_id, created_at);


--
-- Name: ix_audit_logs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_tenant_id ON public.audit_logs USING btree (tenant_id);


--
-- Name: ix_broadcast_campaigns_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_broadcast_campaigns_tenant_id ON public.broadcast_campaigns USING btree (tenant_id);


--
-- Name: ix_broadcast_offers_lead_record_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_broadcast_offers_lead_record_id ON public.broadcast_offers USING btree (lead_record_id);


--
-- Name: ix_broadcast_offers_lock_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_broadcast_offers_lock_expires_at ON public.broadcast_offers USING btree (lock_expires_at);


--
-- Name: ix_broadcast_offers_payment_link_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_broadcast_offers_payment_link_id ON public.broadcast_offers USING btree (payment_link_id);


--
-- Name: ix_broadcast_offers_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_broadcast_offers_status ON public.broadcast_offers USING btree (status);


--
-- Name: ix_broadcast_offers_target_identifier; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_broadcast_offers_target_identifier ON public.broadcast_offers USING btree (target_identifier);


--
-- Name: ix_broadcast_offers_target_profile_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_broadcast_offers_target_profile_id ON public.broadcast_offers USING btree (target_profile_id);


--
-- Name: ix_broadcast_offers_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_broadcast_offers_tenant_id ON public.broadcast_offers USING btree (tenant_id);


--
-- Name: ix_business_blueprints_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_blueprints_tenant_id ON public.business_blueprints USING btree (tenant_id);


--
-- Name: ix_business_invoices_customer_profile_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_invoices_customer_profile_id ON public.business_invoices USING btree (customer_profile_id);


--
-- Name: ix_business_invoices_invoice_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_invoices_invoice_number ON public.business_invoices USING btree (invoice_number);


--
-- Name: ix_business_invoices_issued_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_invoices_issued_at ON public.business_invoices USING btree (issued_at);


--
-- Name: ix_business_invoices_lead_record_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_invoices_lead_record_id ON public.business_invoices USING btree (lead_record_id);


--
-- Name: ix_business_invoices_payment_transaction_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_invoices_payment_transaction_id ON public.business_invoices USING btree (payment_transaction_id);


--
-- Name: ix_business_invoices_quotation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_invoices_quotation_id ON public.business_invoices USING btree (quotation_id);


--
-- Name: ix_business_invoices_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_invoices_status ON public.business_invoices USING btree (status);


--
-- Name: ix_business_invoices_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_invoices_tenant_id ON public.business_invoices USING btree (tenant_id);


--
-- Name: ix_business_rules_is_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_rules_is_active ON public.business_rules USING btree (is_active);


--
-- Name: ix_business_rules_rule_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_rules_rule_type ON public.business_rules USING btree (rule_type);


--
-- Name: ix_business_rules_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_business_rules_tenant_id ON public.business_rules USING btree (tenant_id);


--
-- Name: ix_capability_matrix_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_capability_matrix_tenant_id ON public.capability_matrix USING btree (tenant_id);


--
-- Name: ix_catalog_items_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_catalog_items_category ON public.catalog_items USING btree (category);


--
-- Name: ix_catalog_items_is_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_catalog_items_is_active ON public.catalog_items USING btree (is_active);


--
-- Name: ix_catalog_items_item_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_catalog_items_item_type ON public.catalog_items USING btree (item_type);


--
-- Name: ix_catalog_items_sku_code; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_catalog_items_sku_code ON public.catalog_items USING btree (sku_code);


--
-- Name: ix_catalog_items_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_catalog_items_tenant_id ON public.catalog_items USING btree (tenant_id);


--
-- Name: ix_channel_outbox_channel; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_channel_outbox_channel ON public.channel_outbox USING btree (channel);


--
-- Name: ix_channel_outbox_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_channel_outbox_status ON public.channel_outbox USING btree (status);


--
-- Name: ix_channel_outbox_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_channel_outbox_tenant_id ON public.channel_outbox USING btree (tenant_id);


--
-- Name: ix_contacts_phone_e164; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_phone_e164 ON public.contacts USING btree (phone_e164);


--
-- Name: ix_contacts_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_tenant_id ON public.contacts USING btree (tenant_id);


--
-- Name: ix_conversation_feedback_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_feedback_agent_id ON public.conversation_feedback USING btree (agent_id);


--
-- Name: ix_conversation_feedback_customer_profile_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_feedback_customer_profile_id ON public.conversation_feedback USING btree (customer_profile_id);


--
-- Name: ix_conversation_feedback_external_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_feedback_external_user_id ON public.conversation_feedback USING btree (external_user_id);


--
-- Name: ix_conversation_feedback_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_feedback_tenant_id ON public.conversation_feedback USING btree (tenant_id);


--
-- Name: ix_conversations_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_agent_id ON public.conversations USING btree (agent_id);


--
-- Name: ix_conversations_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_tenant_id ON public.conversations USING btree (tenant_id);


--
-- Name: ix_cost_ledger_entries_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_cost_ledger_entries_agent_id ON public.cost_ledger_entries USING btree (agent_id);


--
-- Name: ix_cost_ledger_entries_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_cost_ledger_entries_category ON public.cost_ledger_entries USING btree (category);


--
-- Name: ix_cost_ledger_entries_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_cost_ledger_entries_created_at ON public.cost_ledger_entries USING btree (created_at);


--
-- Name: ix_cost_ledger_entries_model_tier; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_cost_ledger_entries_model_tier ON public.cost_ledger_entries USING btree (model_tier);


--
-- Name: ix_cost_ledger_entries_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_cost_ledger_entries_tenant_id ON public.cost_ledger_entries USING btree (tenant_id);


--
-- Name: ix_cost_ledger_idem; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_cost_ledger_idem ON public.cost_ledger_entries USING btree (idempotency_key);


--
-- Name: ix_cost_ledger_tenant_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_cost_ledger_tenant_created ON public.cost_ledger_entries USING btree (tenant_id, created_at);


--
-- Name: ix_customer_profiles_audience_role; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customer_profiles_audience_role ON public.customer_profiles USING btree (audience_role);


--
-- Name: ix_customer_profiles_external_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customer_profiles_external_user_id ON public.customer_profiles USING btree (external_user_id);


--
-- Name: ix_customer_profiles_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_customer_profiles_tenant_id ON public.customer_profiles USING btree (tenant_id);


--
-- Name: ix_document_chunks_document_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_document_chunks_document_id ON public.document_chunks USING btree (document_id);


--
-- Name: ix_document_chunks_knowledge_base_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_document_chunks_knowledge_base_id ON public.document_chunks USING btree (knowledge_base_id);


--
-- Name: ix_document_chunks_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_document_chunks_tenant_id ON public.document_chunks USING btree (tenant_id);


--
-- Name: ix_document_chunks_vec_hnsw; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_document_chunks_vec_hnsw ON public.document_chunks USING hnsw (embedding_vec public.vector_cosine_ops);


--
-- Name: ix_documents_knowledge_base_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_documents_knowledge_base_id ON public.documents USING btree (knowledge_base_id);


--
-- Name: ix_documents_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_documents_tenant_id ON public.documents USING btree (tenant_id);


--
-- Name: ix_email_delivery_logs_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_delivery_logs_conversation_id ON public.email_delivery_logs USING btree (conversation_id);


--
-- Name: ix_email_delivery_logs_event_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_delivery_logs_event_type ON public.email_delivery_logs USING btree (event_type);


--
-- Name: ix_email_delivery_logs_idempotency_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_delivery_logs_idempotency_key ON public.email_delivery_logs USING btree (idempotency_key);


--
-- Name: ix_email_delivery_logs_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_delivery_logs_status ON public.email_delivery_logs USING btree (status);


--
-- Name: ix_email_delivery_logs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_delivery_logs_tenant_id ON public.email_delivery_logs USING btree (tenant_id);


--
-- Name: ix_email_drafts_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_drafts_agent_id ON public.email_drafts USING btree (agent_id);


--
-- Name: ix_email_drafts_approval_request_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_drafts_approval_request_id ON public.email_drafts USING btree (approval_request_id);


--
-- Name: ix_email_drafts_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_drafts_conversation_id ON public.email_drafts USING btree (conversation_id);


--
-- Name: ix_email_drafts_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_drafts_tenant_id ON public.email_drafts USING btree (tenant_id);


--
-- Name: ix_eval_suites_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_eval_suites_agent_id ON public.eval_suites USING btree (agent_id);


--
-- Name: ix_eval_suites_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_eval_suites_tenant_id ON public.eval_suites USING btree (tenant_id);


--
-- Name: ix_flow_runs_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_flow_runs_conversation_id ON public.flow_runs USING btree (conversation_id);


--
-- Name: ix_flow_runs_flow_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_flow_runs_flow_id ON public.flow_runs USING btree (flow_id);


--
-- Name: ix_flow_runs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_flow_runs_tenant_id ON public.flow_runs USING btree (tenant_id);


--
-- Name: ix_flows_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_flows_agent_id ON public.flows USING btree (agent_id);


--
-- Name: ix_flows_audience_role; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_flows_audience_role ON public.flows USING btree (audience_role);


--
-- Name: ix_flows_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_flows_tenant_id ON public.flows USING btree (tenant_id);


--
-- Name: ix_generated_files_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_generated_files_tenant_id ON public.generated_files USING btree (tenant_id);


--
-- Name: ix_growth_campaign_links_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_growth_campaign_links_agent_id ON public.growth_campaign_links USING btree (agent_id);


--
-- Name: ix_growth_campaign_links_catalog_item_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_growth_campaign_links_catalog_item_id ON public.growth_campaign_links USING btree (catalog_item_id);


--
-- Name: ix_growth_campaign_links_short_code; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_growth_campaign_links_short_code ON public.growth_campaign_links USING btree (short_code);


--
-- Name: ix_growth_campaign_links_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_growth_campaign_links_tenant_id ON public.growth_campaign_links USING btree (tenant_id);


--
-- Name: ix_ingestion_jobs_document_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ingestion_jobs_document_id ON public.ingestion_jobs USING btree (document_id);


--
-- Name: ix_ingestion_jobs_knowledge_base_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ingestion_jobs_knowledge_base_id ON public.ingestion_jobs USING btree (knowledge_base_id);


--
-- Name: ix_ingestion_jobs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ingestion_jobs_tenant_id ON public.ingestion_jobs USING btree (tenant_id);


--
-- Name: ix_knowledge_bases_audience_role; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_knowledge_bases_audience_role ON public.knowledge_bases USING btree (audience_role);


--
-- Name: ix_knowledge_bases_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_knowledge_bases_tenant_id ON public.knowledge_bases USING btree (tenant_id);


--
-- Name: ix_knowledge_gaps_normalized_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_knowledge_gaps_normalized_key ON public.knowledge_gaps USING btree (normalized_key);


--
-- Name: ix_knowledge_gaps_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_knowledge_gaps_status ON public.knowledge_gaps USING btree (status);


--
-- Name: ix_knowledge_gaps_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_knowledge_gaps_tenant_id ON public.knowledge_gaps USING btree (tenant_id);


--
-- Name: ix_lead_records_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_agent_id ON public.lead_records USING btree (agent_id);


--
-- Name: ix_lead_records_ai_score; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_ai_score ON public.lead_records USING btree (ai_score);


--
-- Name: ix_lead_records_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_conversation_id ON public.lead_records USING btree (conversation_id);


--
-- Name: ix_lead_records_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_created_at ON public.lead_records USING btree (created_at);


--
-- Name: ix_lead_records_customer_profile_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_customer_profile_id ON public.lead_records USING btree (customer_profile_id);


--
-- Name: ix_lead_records_domain_adapter; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_domain_adapter ON public.lead_records USING btree (domain_adapter);


--
-- Name: ix_lead_records_external_ref_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_external_ref_id ON public.lead_records USING btree (external_ref_id);


--
-- Name: ix_lead_records_intent_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_intent_type ON public.lead_records USING btree (intent_type);


--
-- Name: ix_lead_records_reference_code; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_reference_code ON public.lead_records USING btree (reference_code);


--
-- Name: ix_lead_records_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_status ON public.lead_records USING btree (status);


--
-- Name: ix_lead_records_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_tenant_id ON public.lead_records USING btree (tenant_id);


--
-- Name: ix_lead_records_workflow_stage; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_records_workflow_stage ON public.lead_records USING btree (workflow_stage);


--
-- Name: ix_login_logs_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_login_logs_created_at ON public.login_logs USING btree (created_at);


--
-- Name: ix_login_logs_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_login_logs_email ON public.login_logs USING btree (email);


--
-- Name: ix_login_logs_ip_address; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_login_logs_ip_address ON public.login_logs USING btree (ip_address);


--
-- Name: ix_login_logs_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_login_logs_status ON public.login_logs USING btree (status);


--
-- Name: ix_login_logs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_login_logs_tenant_id ON public.login_logs USING btree (tenant_id);


--
-- Name: ix_login_logs_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_login_logs_user_id ON public.login_logs USING btree (user_id);


--
-- Name: ix_mcp_connections_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_connections_tenant_id ON public.mcp_connections USING btree (tenant_id);


--
-- Name: ix_mcp_execution_logs_connection_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_execution_logs_connection_id ON public.mcp_execution_logs USING btree (connection_id);


--
-- Name: ix_mcp_execution_logs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mcp_execution_logs_tenant_id ON public.mcp_execution_logs USING btree (tenant_id);


--
-- Name: ix_messages_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_conversation_id ON public.messages USING btree (conversation_id);


--
-- Name: ix_messages_tenant_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_tenant_created ON public.messages USING btree (tenant_id, created_at);


--
-- Name: ix_messages_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_tenant_id ON public.messages USING btree (tenant_id);


--
-- Name: ix_metered_invoices_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_metered_invoices_status ON public.metered_invoices USING btree (status);


--
-- Name: ix_metered_invoices_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_metered_invoices_tenant_id ON public.metered_invoices USING btree (tenant_id);


--
-- Name: ix_outbox_status_retry; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_outbox_status_retry ON public.channel_outbox USING btree (status, next_retry_at);


--
-- Name: ix_payment_gateway_configs_provider; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_payment_gateway_configs_provider ON public.payment_gateway_configs USING btree (provider);


--
-- Name: ix_payment_links_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_payment_links_scope ON public.payment_links USING btree (scope);


--
-- Name: ix_payment_links_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_payment_links_status ON public.payment_links USING btree (status);


--
-- Name: ix_payment_transactions_gateway_config_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_payment_transactions_gateway_config_id ON public.payment_transactions USING btree (gateway_config_id);


--
-- Name: ix_pgw_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_pgw_scope ON public.payment_gateway_configs USING btree (scope);


--
-- Name: ix_pgw_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_pgw_tenant_id ON public.payment_gateway_configs USING btree (tenant_id);


--
-- Name: ix_platform_incidents_error_code; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_platform_incidents_error_code ON public.platform_incidents USING btree (error_code);


--
-- Name: ix_platform_incidents_fingerprint; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_platform_incidents_fingerprint ON public.platform_incidents USING btree (fingerprint);


--
-- Name: ix_platform_incidents_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_platform_incidents_source ON public.platform_incidents USING btree (source);


--
-- Name: ix_platform_incidents_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_platform_incidents_status ON public.platform_incidents USING btree (status);


--
-- Name: ix_platform_incidents_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_platform_incidents_tenant_id ON public.platform_incidents USING btree (tenant_id);


--
-- Name: ix_plink_short_code; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_plink_short_code ON public.payment_links USING btree (short_code);


--
-- Name: ix_plink_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_plink_tenant_id ON public.payment_links USING btree (tenant_id);


--
-- Name: ix_ptx_link_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ptx_link_id ON public.payment_transactions USING btree (payment_link_id);


--
-- Name: ix_ptx_order_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ptx_order_id ON public.payment_transactions USING btree (provider_order_id);


--
-- Name: ix_quotation_line_items_quotation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotation_line_items_quotation_id ON public.quotation_line_items USING btree (quotation_id);


--
-- Name: ix_quotation_line_items_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotation_line_items_tenant_id ON public.quotation_line_items USING btree (tenant_id);


--
-- Name: ix_quotations_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotations_created_at ON public.quotations USING btree (created_at);


--
-- Name: ix_quotations_customer_profile_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotations_customer_profile_id ON public.quotations USING btree (customer_profile_id);


--
-- Name: ix_quotations_lead_record_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotations_lead_record_id ON public.quotations USING btree (lead_record_id);


--
-- Name: ix_quotations_quote_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotations_quote_number ON public.quotations USING btree (quote_number);


--
-- Name: ix_quotations_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotations_status ON public.quotations USING btree (status);


--
-- Name: ix_quotations_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotations_tenant_id ON public.quotations USING btree (tenant_id);


--
-- Name: ix_secret_vault_entries_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_secret_vault_entries_tenant_id ON public.secret_vault_entries USING btree (tenant_id);


--
-- Name: ix_setup_actions_idempotency_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_actions_idempotency_key ON public.setup_actions USING btree (idempotency_key);


--
-- Name: ix_setup_actions_plan_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_actions_plan_id ON public.setup_actions USING btree (plan_id);


--
-- Name: ix_setup_actions_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_actions_status ON public.setup_actions USING btree (status);


--
-- Name: ix_setup_actions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_actions_tenant_id ON public.setup_actions USING btree (tenant_id);


--
-- Name: ix_setup_plans_blueprint_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_plans_blueprint_id ON public.setup_plans USING btree (blueprint_id);


--
-- Name: ix_setup_plans_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_plans_status ON public.setup_plans USING btree (status);


--
-- Name: ix_setup_plans_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_plans_tenant_id ON public.setup_plans USING btree (tenant_id);


--
-- Name: ix_setup_questions_plan_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_questions_plan_id ON public.setup_questions USING btree (plan_id);


--
-- Name: ix_setup_questions_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_questions_status ON public.setup_questions USING btree (status);


--
-- Name: ix_setup_questions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_setup_questions_tenant_id ON public.setup_questions USING btree (tenant_id);


--
-- Name: ix_social_channel_configs_platform; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_channel_configs_platform ON public.social_channel_configs USING btree (platform);


--
-- Name: ix_social_channel_configs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_social_channel_configs_tenant_id ON public.social_channel_configs USING btree (tenant_id);


--
-- Name: ix_tenant_api_keys_is_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_api_keys_is_active ON public.tenant_api_keys USING btree (is_active);


--
-- Name: ix_tenant_api_keys_key_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_api_keys_key_hash ON public.tenant_api_keys USING btree (key_hash);


--
-- Name: ix_tenant_api_keys_key_prefix; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_api_keys_key_prefix ON public.tenant_api_keys USING btree (key_prefix);


--
-- Name: ix_tenant_api_keys_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_api_keys_tenant_id ON public.tenant_api_keys USING btree (tenant_id);


--
-- Name: ix_tenant_control_configs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_tenant_control_configs_tenant_id ON public.tenant_control_configs USING btree (tenant_id);


--
-- Name: ix_tenant_email_configs_is_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_email_configs_is_active ON public.tenant_email_configs USING btree (is_active);


--
-- Name: ix_tenant_email_configs_is_default; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_email_configs_is_default ON public.tenant_email_configs USING btree (is_default);


--
-- Name: ix_tenant_email_configs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_email_configs_tenant_id ON public.tenant_email_configs USING btree (tenant_id);


--
-- Name: ix_tenant_memberships_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_memberships_tenant_id ON public.tenant_memberships USING btree (tenant_id);


--
-- Name: ix_tenant_memberships_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_memberships_user_id ON public.tenant_memberships USING btree (user_id);


--
-- Name: ix_tenant_plugins_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_plugins_tenant_id ON public.tenant_plugins USING btree (tenant_id);


--
-- Name: ix_tenant_roles_role_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_roles_role_scope ON public.tenant_roles USING btree (role_scope);


--
-- Name: ix_tenant_roles_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_roles_tenant_id ON public.tenant_roles USING btree (tenant_id);


--
-- Name: ix_tenant_usage_quotas_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenant_usage_quotas_tenant_id ON public.tenant_usage_quotas USING btree (tenant_id);


--
-- Name: ix_tenants_slug; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_tenants_slug ON public.tenants USING btree (slug);


--
-- Name: ix_tool_exec_tenant_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_exec_tenant_created ON public.tool_executions USING btree (tenant_id, created_at);


--
-- Name: ix_tool_executions_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_executions_agent_id ON public.tool_executions USING btree (agent_id);


--
-- Name: ix_tool_executions_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_executions_conversation_id ON public.tool_executions USING btree (conversation_id);


--
-- Name: ix_tool_executions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_executions_tenant_id ON public.tool_executions USING btree (tenant_id);


--
-- Name: ix_tool_executions_tool_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_executions_tool_id ON public.tool_executions USING btree (tool_id);


--
-- Name: ix_tool_idempotency_records_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_idempotency_records_tenant_id ON public.tool_idempotency_records USING btree (tenant_id);


--
-- Name: ix_tool_idempotency_records_tool_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tool_idempotency_records_tool_id ON public.tool_idempotency_records USING btree (tool_id);


--
-- Name: ix_users_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_users_email ON public.users USING btree (email);


--
-- Name: ix_voice_call_events_call_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_voice_call_events_call_id ON public.voice_call_events USING btree (call_id);


--
-- Name: ix_voice_call_events_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_voice_call_events_tenant_id ON public.voice_call_events USING btree (tenant_id);


--
-- Name: ix_voice_calls_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_voice_calls_agent_id ON public.voice_calls USING btree (agent_id);


--
-- Name: ix_voice_calls_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_voice_calls_conversation_id ON public.voice_calls USING btree (conversation_id);


--
-- Name: ix_voice_calls_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_voice_calls_tenant_id ON public.voice_calls USING btree (tenant_id);


--
-- Name: ix_voice_calls_voice_channel_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_voice_calls_voice_channel_id ON public.voice_calls USING btree (voice_channel_id);


--
-- Name: ix_voice_channels_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_voice_channels_agent_id ON public.voice_channels USING btree (agent_id);


--
-- Name: ix_voice_channels_phone_did; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_voice_channels_phone_did ON public.voice_channels USING btree (phone_did);


--
-- Name: ix_voice_channels_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_voice_channels_tenant_id ON public.voice_channels USING btree (tenant_id);


--
-- Name: ix_wallet_owner_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_wallet_owner_id ON public.wallet_accounts USING btree (owner_id);


--
-- Name: ix_wallet_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_wallet_tenant_id ON public.wallet_accounts USING btree (tenant_id);


--
-- Name: ix_whatsapp_channels_agent_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_whatsapp_channels_agent_id ON public.whatsapp_channels USING btree (agent_id);


--
-- Name: ix_whatsapp_channels_phone_number_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_whatsapp_channels_phone_number_id ON public.whatsapp_channels USING btree (phone_number_id);


--
-- Name: ix_whatsapp_channels_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_whatsapp_channels_tenant_id ON public.whatsapp_channels USING btree (tenant_id);


--
-- Name: ix_whatsapp_sessions_channel_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_whatsapp_sessions_channel_id ON public.whatsapp_sessions USING btree (channel_id);


--
-- Name: ix_whatsapp_sessions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_whatsapp_sessions_tenant_id ON public.whatsapp_sessions USING btree (tenant_id);


--
-- Name: ix_whatsapp_templates_channel_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_whatsapp_templates_channel_id ON public.whatsapp_templates USING btree (channel_id);


--
-- Name: ix_whatsapp_templates_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_whatsapp_templates_tenant_id ON public.whatsapp_templates USING btree (tenant_id);


--
-- Name: ix_wledger_wallet_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_wledger_wallet_id ON public.wallet_ledger USING btree (wallet_id);


--
-- Name: uq_global_role_template_key_ind; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_global_role_template_key_ind ON public.tenant_roles USING btree (role_key, industry) WHERE (tenant_id IS NULL);


--
-- Name: agent_delegation_rules agent_delegation_rules_source_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_delegation_rules
    ADD CONSTRAINT agent_delegation_rules_source_agent_id_fkey FOREIGN KEY (source_agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_delegation_rules agent_delegation_rules_target_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_delegation_rules
    ADD CONSTRAINT agent_delegation_rules_target_agent_id_fkey FOREIGN KEY (target_agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_delegation_rules agent_delegation_rules_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_delegation_rules
    ADD CONSTRAINT agent_delegation_rules_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_execution_runs agent_execution_runs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_execution_runs
    ADD CONSTRAINT agent_execution_runs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: agent_execution_runs agent_execution_runs_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_execution_runs
    ADD CONSTRAINT agent_execution_runs_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: agent_execution_runs agent_execution_runs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_execution_runs
    ADD CONSTRAINT agent_execution_runs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_execution_steps agent_execution_steps_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_execution_steps
    ADD CONSTRAINT agent_execution_steps_run_id_fkey FOREIGN KEY (run_id) REFERENCES public.agent_execution_runs(id) ON DELETE CASCADE;


--
-- Name: agent_execution_steps agent_execution_steps_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_execution_steps
    ADD CONSTRAINT agent_execution_steps_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_knowledge_bases agent_knowledge_bases_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_knowledge_bases
    ADD CONSTRAINT agent_knowledge_bases_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_knowledge_bases agent_knowledge_bases_knowledge_base_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_knowledge_bases
    ADD CONSTRAINT agent_knowledge_bases_knowledge_base_id_fkey FOREIGN KEY (knowledge_base_id) REFERENCES public.knowledge_bases(id) ON DELETE CASCADE;


--
-- Name: agent_knowledge_bases agent_knowledge_bases_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_knowledge_bases
    ADD CONSTRAINT agent_knowledge_bases_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_routines agent_routines_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_routines
    ADD CONSTRAINT agent_routines_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_routines agent_routines_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_routines
    ADD CONSTRAINT agent_routines_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_run_logs agent_run_logs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_run_logs
    ADD CONSTRAINT agent_run_logs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_run_logs agent_run_logs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_run_logs
    ADD CONSTRAINT agent_run_logs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_schedule_configs agent_schedule_configs_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_schedule_configs
    ADD CONSTRAINT agent_schedule_configs_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_schedule_configs agent_schedule_configs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_schedule_configs
    ADD CONSTRAINT agent_schedule_configs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_tools agent_tools_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_tools
    ADD CONSTRAINT agent_tools_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_tools agent_tools_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_tools
    ADD CONSTRAINT agent_tools_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_tools agent_tools_tool_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_tools
    ADD CONSTRAINT agent_tools_tool_id_fkey FOREIGN KEY (tool_id) REFERENCES public.api_tools(id) ON DELETE CASCADE;


--
-- Name: agent_versions agent_versions_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_versions
    ADD CONSTRAINT agent_versions_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: agent_versions agent_versions_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_versions
    ADD CONSTRAINT agent_versions_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: agent_versions agent_versions_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_versions
    ADD CONSTRAINT agent_versions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agents agents_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agents
    ADD CONSTRAINT agents_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: ai_model_configs ai_model_configs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_model_configs
    ADD CONSTRAINT ai_model_configs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: ai_model_configs ai_model_configs_vault_entry_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_model_configs
    ADD CONSTRAINT ai_model_configs_vault_entry_id_fkey FOREIGN KEY (vault_entry_id) REFERENCES public.secret_vault_entries(id) ON DELETE SET NULL;


--
-- Name: api_connections api_connections_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_connections
    ADD CONSTRAINT api_connections_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: api_request_logs api_request_logs_actor_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_request_logs
    ADD CONSTRAINT api_request_logs_actor_user_id_fkey FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: api_request_logs api_request_logs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_request_logs
    ADD CONSTRAINT api_request_logs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: api_tools api_tools_connection_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_tools
    ADD CONSTRAINT api_tools_connection_id_fkey FOREIGN KEY (connection_id) REFERENCES public.api_connections(id) ON DELETE CASCADE;


--
-- Name: api_tools api_tools_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_tools
    ADD CONSTRAINT api_tools_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: approval_requests approval_requests_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approval_requests
    ADD CONSTRAINT approval_requests_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: approval_requests approval_requests_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approval_requests
    ADD CONSTRAINT approval_requests_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: approval_requests approval_requests_flow_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approval_requests
    ADD CONSTRAINT approval_requests_flow_run_id_fkey FOREIGN KEY (flow_run_id) REFERENCES public.flow_runs(id) ON DELETE SET NULL;


--
-- Name: approval_requests approval_requests_reviewed_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approval_requests
    ADD CONSTRAINT approval_requests_reviewed_by_user_id_fkey FOREIGN KEY (reviewed_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: approval_requests approval_requests_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.approval_requests
    ADD CONSTRAINT approval_requests_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: audit_logs audit_logs_actor_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_actor_user_id_fkey FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: audit_logs audit_logs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE SET NULL;


--
-- Name: broadcast_campaigns broadcast_campaigns_template_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.broadcast_campaigns
    ADD CONSTRAINT broadcast_campaigns_template_id_fkey FOREIGN KEY (template_id) REFERENCES public.whatsapp_templates(id) ON DELETE SET NULL;


--
-- Name: broadcast_campaigns broadcast_campaigns_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.broadcast_campaigns
    ADD CONSTRAINT broadcast_campaigns_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: broadcast_offers broadcast_offers_lead_record_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.broadcast_offers
    ADD CONSTRAINT broadcast_offers_lead_record_id_fkey FOREIGN KEY (lead_record_id) REFERENCES public.lead_records(id) ON DELETE CASCADE;


--
-- Name: broadcast_offers broadcast_offers_payment_link_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.broadcast_offers
    ADD CONSTRAINT broadcast_offers_payment_link_id_fkey FOREIGN KEY (payment_link_id) REFERENCES public.payment_links(id) ON DELETE SET NULL;


--
-- Name: broadcast_offers broadcast_offers_target_profile_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.broadcast_offers
    ADD CONSTRAINT broadcast_offers_target_profile_id_fkey FOREIGN KEY (target_profile_id) REFERENCES public.customer_profiles(id) ON DELETE SET NULL;


--
-- Name: broadcast_offers broadcast_offers_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.broadcast_offers
    ADD CONSTRAINT broadcast_offers_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: business_blueprints business_blueprints_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_blueprints
    ADD CONSTRAINT business_blueprints_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: business_blueprints business_blueprints_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_blueprints
    ADD CONSTRAINT business_blueprints_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: business_invoices business_invoices_customer_profile_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_invoices
    ADD CONSTRAINT business_invoices_customer_profile_id_fkey FOREIGN KEY (customer_profile_id) REFERENCES public.customer_profiles(id) ON DELETE SET NULL;


--
-- Name: business_invoices business_invoices_lead_record_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_invoices
    ADD CONSTRAINT business_invoices_lead_record_id_fkey FOREIGN KEY (lead_record_id) REFERENCES public.lead_records(id) ON DELETE SET NULL;


--
-- Name: business_invoices business_invoices_payment_transaction_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_invoices
    ADD CONSTRAINT business_invoices_payment_transaction_id_fkey FOREIGN KEY (payment_transaction_id) REFERENCES public.payment_transactions(id) ON DELETE SET NULL;


--
-- Name: business_invoices business_invoices_pdf_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_invoices
    ADD CONSTRAINT business_invoices_pdf_file_id_fkey FOREIGN KEY (pdf_file_id) REFERENCES public.generated_files(id) ON DELETE SET NULL;


--
-- Name: business_invoices business_invoices_quotation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_invoices
    ADD CONSTRAINT business_invoices_quotation_id_fkey FOREIGN KEY (quotation_id) REFERENCES public.quotations(id) ON DELETE SET NULL;


--
-- Name: business_invoices business_invoices_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_invoices
    ADD CONSTRAINT business_invoices_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: business_rules business_rules_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_rules
    ADD CONSTRAINT business_rules_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: capability_matrix capability_matrix_blueprint_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capability_matrix
    ADD CONSTRAINT capability_matrix_blueprint_id_fkey FOREIGN KEY (blueprint_id) REFERENCES public.business_blueprints(id) ON DELETE SET NULL;


--
-- Name: capability_matrix capability_matrix_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capability_matrix
    ADD CONSTRAINT capability_matrix_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: catalog_items catalog_items_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.catalog_items
    ADD CONSTRAINT catalog_items_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: channel_outbox channel_outbox_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.channel_outbox
    ADD CONSTRAINT channel_outbox_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: contacts contacts_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT contacts_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: conversation_feedback conversation_feedback_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_feedback
    ADD CONSTRAINT conversation_feedback_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: conversation_feedback conversation_feedback_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_feedback
    ADD CONSTRAINT conversation_feedback_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;


--
-- Name: conversation_feedback conversation_feedback_customer_profile_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_feedback
    ADD CONSTRAINT conversation_feedback_customer_profile_id_fkey FOREIGN KEY (customer_profile_id) REFERENCES public.customer_profiles(id) ON DELETE SET NULL;


--
-- Name: conversation_feedback conversation_feedback_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_feedback
    ADD CONSTRAINT conversation_feedback_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: conversations conversations_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: conversations conversations_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: cost_ledger_entries cost_ledger_entries_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cost_ledger_entries
    ADD CONSTRAINT cost_ledger_entries_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: cost_ledger_entries cost_ledger_entries_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.cost_ledger_entries
    ADD CONSTRAINT cost_ledger_entries_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: customer_profiles customer_profiles_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.customer_profiles
    ADD CONSTRAINT customer_profiles_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: document_chunks document_chunks_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_chunks
    ADD CONSTRAINT document_chunks_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.documents(id) ON DELETE CASCADE;


--
-- Name: document_chunks document_chunks_knowledge_base_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_chunks
    ADD CONSTRAINT document_chunks_knowledge_base_id_fkey FOREIGN KEY (knowledge_base_id) REFERENCES public.knowledge_bases(id) ON DELETE CASCADE;


--
-- Name: document_chunks document_chunks_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_chunks
    ADD CONSTRAINT document_chunks_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: documents documents_knowledge_base_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_knowledge_base_id_fkey FOREIGN KEY (knowledge_base_id) REFERENCES public.knowledge_bases(id) ON DELETE CASCADE;


--
-- Name: documents documents_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: email_delivery_logs email_delivery_logs_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_delivery_logs
    ADD CONSTRAINT email_delivery_logs_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: email_delivery_logs email_delivery_logs_email_config_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_delivery_logs
    ADD CONSTRAINT email_delivery_logs_email_config_id_fkey FOREIGN KEY (email_config_id) REFERENCES public.tenant_email_configs(id) ON DELETE SET NULL;


--
-- Name: email_delivery_logs email_delivery_logs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_delivery_logs
    ADD CONSTRAINT email_delivery_logs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: email_drafts email_drafts_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_drafts
    ADD CONSTRAINT email_drafts_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: email_drafts email_drafts_approval_request_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_drafts
    ADD CONSTRAINT email_drafts_approval_request_id_fkey FOREIGN KEY (approval_request_id) REFERENCES public.approval_requests(id) ON DELETE SET NULL;


--
-- Name: email_drafts email_drafts_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_drafts
    ADD CONSTRAINT email_drafts_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: email_drafts email_drafts_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_drafts
    ADD CONSTRAINT email_drafts_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: eval_suites eval_suites_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.eval_suites
    ADD CONSTRAINT eval_suites_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: eval_suites eval_suites_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.eval_suites
    ADD CONSTRAINT eval_suites_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agents fk_agents_model_config_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agents
    ADD CONSTRAINT fk_agents_model_config_id FOREIGN KEY (model_config_id) REFERENCES public.ai_model_configs(id) ON DELETE SET NULL;


--
-- Name: api_connections fk_api_connections_vault_entry_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.api_connections
    ADD CONSTRAINT fk_api_connections_vault_entry_id FOREIGN KEY (vault_entry_id) REFERENCES public.secret_vault_entries(id) ON DELETE SET NULL;


--
-- Name: mcp_connections fk_mcp_connections_vault_entry_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_connections
    ADD CONSTRAINT fk_mcp_connections_vault_entry_id FOREIGN KEY (vault_entry_id) REFERENCES public.secret_vault_entries(id) ON DELETE SET NULL;


--
-- Name: messages fk_messages_reply_to_message_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT fk_messages_reply_to_message_id FOREIGN KEY (reply_to_message_id) REFERENCES public.messages(id) ON DELETE SET NULL;


--
-- Name: flow_runs flow_runs_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.flow_runs
    ADD CONSTRAINT flow_runs_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: flow_runs flow_runs_flow_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.flow_runs
    ADD CONSTRAINT flow_runs_flow_id_fkey FOREIGN KEY (flow_id) REFERENCES public.flows(id) ON DELETE CASCADE;


--
-- Name: flow_runs flow_runs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.flow_runs
    ADD CONSTRAINT flow_runs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: flows flows_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.flows
    ADD CONSTRAINT flows_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: flows flows_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.flows
    ADD CONSTRAINT flows_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: generated_files generated_files_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.generated_files
    ADD CONSTRAINT generated_files_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: growth_campaign_links growth_campaign_links_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.growth_campaign_links
    ADD CONSTRAINT growth_campaign_links_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: growth_campaign_links growth_campaign_links_catalog_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.growth_campaign_links
    ADD CONSTRAINT growth_campaign_links_catalog_item_id_fkey FOREIGN KEY (catalog_item_id) REFERENCES public.catalog_items(id) ON DELETE SET NULL;


--
-- Name: growth_campaign_links growth_campaign_links_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.growth_campaign_links
    ADD CONSTRAINT growth_campaign_links_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: ingestion_jobs ingestion_jobs_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingestion_jobs
    ADD CONSTRAINT ingestion_jobs_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.documents(id) ON DELETE CASCADE;


--
-- Name: ingestion_jobs ingestion_jobs_knowledge_base_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingestion_jobs
    ADD CONSTRAINT ingestion_jobs_knowledge_base_id_fkey FOREIGN KEY (knowledge_base_id) REFERENCES public.knowledge_bases(id) ON DELETE CASCADE;


--
-- Name: ingestion_jobs ingestion_jobs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingestion_jobs
    ADD CONSTRAINT ingestion_jobs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: knowledge_bases knowledge_bases_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.knowledge_bases
    ADD CONSTRAINT knowledge_bases_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: knowledge_gaps knowledge_gaps_resolved_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.knowledge_gaps
    ADD CONSTRAINT knowledge_gaps_resolved_document_id_fkey FOREIGN KEY (resolved_document_id) REFERENCES public.documents(id) ON DELETE SET NULL;


--
-- Name: knowledge_gaps knowledge_gaps_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.knowledge_gaps
    ADD CONSTRAINT knowledge_gaps_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: lead_records lead_records_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_records
    ADD CONSTRAINT lead_records_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: lead_records lead_records_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_records
    ADD CONSTRAINT lead_records_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: lead_records lead_records_customer_profile_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_records
    ADD CONSTRAINT lead_records_customer_profile_id_fkey FOREIGN KEY (customer_profile_id) REFERENCES public.customer_profiles(id) ON DELETE SET NULL;


--
-- Name: lead_records lead_records_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_records
    ADD CONSTRAINT lead_records_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: login_logs login_logs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.login_logs
    ADD CONSTRAINT login_logs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: login_logs login_logs_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.login_logs
    ADD CONSTRAINT login_logs_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: mcp_connections mcp_connections_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_connections
    ADD CONSTRAINT mcp_connections_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: mcp_execution_logs mcp_execution_logs_connection_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_execution_logs
    ADD CONSTRAINT mcp_execution_logs_connection_id_fkey FOREIGN KEY (connection_id) REFERENCES public.mcp_connections(id) ON DELETE CASCADE;


--
-- Name: mcp_execution_logs mcp_execution_logs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mcp_execution_logs
    ADD CONSTRAINT mcp_execution_logs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: messages messages_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;


--
-- Name: messages messages_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: metered_invoices metered_invoices_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.metered_invoices
    ADD CONSTRAINT metered_invoices_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: payment_gateway_configs payment_gateway_configs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_gateway_configs
    ADD CONSTRAINT payment_gateway_configs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: payment_gateway_configs payment_gateway_configs_vault_entry_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_gateway_configs
    ADD CONSTRAINT payment_gateway_configs_vault_entry_id_fkey FOREIGN KEY (vault_entry_id) REFERENCES public.secret_vault_entries(id) ON DELETE CASCADE;


--
-- Name: payment_links payment_links_default_gateway_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_links
    ADD CONSTRAINT payment_links_default_gateway_id_fkey FOREIGN KEY (default_gateway_id) REFERENCES public.payment_gateway_configs(id) ON DELETE SET NULL;


--
-- Name: payment_links payment_links_selected_gateway_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_links
    ADD CONSTRAINT payment_links_selected_gateway_id_fkey FOREIGN KEY (selected_gateway_id) REFERENCES public.payment_gateway_configs(id) ON DELETE SET NULL;


--
-- Name: payment_links payment_links_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_links
    ADD CONSTRAINT payment_links_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: payment_transactions payment_transactions_gateway_config_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_transactions
    ADD CONSTRAINT payment_transactions_gateway_config_id_fkey FOREIGN KEY (gateway_config_id) REFERENCES public.payment_gateway_configs(id) ON DELETE CASCADE;


--
-- Name: payment_transactions payment_transactions_payment_link_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_transactions
    ADD CONSTRAINT payment_transactions_payment_link_id_fkey FOREIGN KEY (payment_link_id) REFERENCES public.payment_links(id) ON DELETE CASCADE;


--
-- Name: platform_incidents platform_incidents_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_incidents
    ADD CONSTRAINT platform_incidents_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: quotation_line_items quotation_line_items_catalog_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotation_line_items
    ADD CONSTRAINT quotation_line_items_catalog_item_id_fkey FOREIGN KEY (catalog_item_id) REFERENCES public.catalog_items(id) ON DELETE SET NULL;


--
-- Name: quotation_line_items quotation_line_items_quotation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotation_line_items
    ADD CONSTRAINT quotation_line_items_quotation_id_fkey FOREIGN KEY (quotation_id) REFERENCES public.quotations(id) ON DELETE CASCADE;


--
-- Name: quotation_line_items quotation_line_items_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotation_line_items
    ADD CONSTRAINT quotation_line_items_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: quotations quotations_customer_profile_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_customer_profile_id_fkey FOREIGN KEY (customer_profile_id) REFERENCES public.customer_profiles(id) ON DELETE SET NULL;


--
-- Name: quotations quotations_lead_record_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_lead_record_id_fkey FOREIGN KEY (lead_record_id) REFERENCES public.lead_records(id) ON DELETE SET NULL;


--
-- Name: quotations quotations_payment_link_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_payment_link_id_fkey FOREIGN KEY (payment_link_id) REFERENCES public.payment_links(id) ON DELETE SET NULL;


--
-- Name: quotations quotations_pdf_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_pdf_file_id_fkey FOREIGN KEY (pdf_file_id) REFERENCES public.generated_files(id) ON DELETE SET NULL;


--
-- Name: quotations quotations_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotations
    ADD CONSTRAINT quotations_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: secret_vault_entries secret_vault_entries_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.secret_vault_entries
    ADD CONSTRAINT secret_vault_entries_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: setup_actions setup_actions_applied_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_actions
    ADD CONSTRAINT setup_actions_applied_by_user_id_fkey FOREIGN KEY (applied_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: setup_actions setup_actions_plan_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_actions
    ADD CONSTRAINT setup_actions_plan_id_fkey FOREIGN KEY (plan_id) REFERENCES public.setup_plans(id) ON DELETE CASCADE;


--
-- Name: setup_actions setup_actions_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_actions
    ADD CONSTRAINT setup_actions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: setup_plans setup_plans_blueprint_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_plans
    ADD CONSTRAINT setup_plans_blueprint_id_fkey FOREIGN KEY (blueprint_id) REFERENCES public.business_blueprints(id) ON DELETE CASCADE;


--
-- Name: setup_plans setup_plans_parent_plan_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_plans
    ADD CONSTRAINT setup_plans_parent_plan_id_fkey FOREIGN KEY (parent_plan_id) REFERENCES public.setup_plans(id) ON DELETE SET NULL;


--
-- Name: setup_plans setup_plans_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_plans
    ADD CONSTRAINT setup_plans_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: setup_questions setup_questions_plan_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_questions
    ADD CONSTRAINT setup_questions_plan_id_fkey FOREIGN KEY (plan_id) REFERENCES public.setup_plans(id) ON DELETE CASCADE;


--
-- Name: setup_questions setup_questions_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.setup_questions
    ADD CONSTRAINT setup_questions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: social_channel_configs social_channel_configs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_channel_configs
    ADD CONSTRAINT social_channel_configs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: social_channel_configs social_channel_configs_vault_secret_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.social_channel_configs
    ADD CONSTRAINT social_channel_configs_vault_secret_id_fkey FOREIGN KEY (vault_secret_id) REFERENCES public.secret_vault_entries(id) ON DELETE SET NULL;


--
-- Name: tenant_api_keys tenant_api_keys_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_api_keys
    ADD CONSTRAINT tenant_api_keys_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: tenant_api_keys tenant_api_keys_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_api_keys
    ADD CONSTRAINT tenant_api_keys_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tenant_control_configs tenant_control_configs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_control_configs
    ADD CONSTRAINT tenant_control_configs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tenant_email_configs tenant_email_configs_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_email_configs
    ADD CONSTRAINT tenant_email_configs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tenant_email_configs tenant_email_configs_vault_entry_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_email_configs
    ADD CONSTRAINT tenant_email_configs_vault_entry_id_fkey FOREIGN KEY (vault_entry_id) REFERENCES public.secret_vault_entries(id) ON DELETE SET NULL;


--
-- Name: tenant_memberships tenant_memberships_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_memberships
    ADD CONSTRAINT tenant_memberships_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tenant_memberships tenant_memberships_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_memberships
    ADD CONSTRAINT tenant_memberships_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: tenant_plugins tenant_plugins_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_plugins
    ADD CONSTRAINT tenant_plugins_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tenant_plugins tenant_plugins_vault_entry_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_plugins
    ADD CONSTRAINT tenant_plugins_vault_entry_id_fkey FOREIGN KEY (vault_entry_id) REFERENCES public.secret_vault_entries(id) ON DELETE SET NULL;


--
-- Name: tenant_roles tenant_roles_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_roles
    ADD CONSTRAINT tenant_roles_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tenant_setup_locks tenant_setup_locks_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_setup_locks
    ADD CONSTRAINT tenant_setup_locks_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tenant_usage_quotas tenant_usage_quotas_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_usage_quotas
    ADD CONSTRAINT tenant_usage_quotas_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tool_executions tool_executions_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_executions
    ADD CONSTRAINT tool_executions_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE SET NULL;


--
-- Name: tool_executions tool_executions_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_executions
    ADD CONSTRAINT tool_executions_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: tool_executions tool_executions_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_executions
    ADD CONSTRAINT tool_executions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tool_executions tool_executions_tool_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_executions
    ADD CONSTRAINT tool_executions_tool_id_fkey FOREIGN KEY (tool_id) REFERENCES public.api_tools(id) ON DELETE CASCADE;


--
-- Name: tool_idempotency_records tool_idempotency_records_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_idempotency_records
    ADD CONSTRAINT tool_idempotency_records_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: tool_idempotency_records tool_idempotency_records_tool_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_idempotency_records
    ADD CONSTRAINT tool_idempotency_records_tool_id_fkey FOREIGN KEY (tool_id) REFERENCES public.api_tools(id) ON DELETE CASCADE;


--
-- Name: voice_call_events voice_call_events_call_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_call_events
    ADD CONSTRAINT voice_call_events_call_id_fkey FOREIGN KEY (call_id) REFERENCES public.voice_calls(id) ON DELETE CASCADE;


--
-- Name: voice_call_events voice_call_events_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_call_events
    ADD CONSTRAINT voice_call_events_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: voice_calls voice_calls_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_calls
    ADD CONSTRAINT voice_calls_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: voice_calls voice_calls_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_calls
    ADD CONSTRAINT voice_calls_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: voice_calls voice_calls_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_calls
    ADD CONSTRAINT voice_calls_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: voice_calls voice_calls_voice_channel_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_calls
    ADD CONSTRAINT voice_calls_voice_channel_id_fkey FOREIGN KEY (voice_channel_id) REFERENCES public.voice_channels(id) ON DELETE CASCADE;


--
-- Name: voice_channels voice_channels_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_channels
    ADD CONSTRAINT voice_channels_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: voice_channels voice_channels_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_channels
    ADD CONSTRAINT voice_channels_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: voice_channels voice_channels_vault_entry_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.voice_channels
    ADD CONSTRAINT voice_channels_vault_entry_id_fkey FOREIGN KEY (vault_entry_id) REFERENCES public.secret_vault_entries(id) ON DELETE RESTRICT;


--
-- Name: wallet_accounts wallet_accounts_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.wallet_accounts
    ADD CONSTRAINT wallet_accounts_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: wallet_ledger wallet_ledger_wallet_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.wallet_ledger
    ADD CONSTRAINT wallet_ledger_wallet_id_fkey FOREIGN KEY (wallet_id) REFERENCES public.wallet_accounts(id) ON DELETE CASCADE;


--
-- Name: whatsapp_channels whatsapp_channels_agent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_channels
    ADD CONSTRAINT whatsapp_channels_agent_id_fkey FOREIGN KEY (agent_id) REFERENCES public.agents(id) ON DELETE CASCADE;


--
-- Name: whatsapp_channels whatsapp_channels_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_channels
    ADD CONSTRAINT whatsapp_channels_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: whatsapp_channels whatsapp_channels_vault_entry_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_channels
    ADD CONSTRAINT whatsapp_channels_vault_entry_id_fkey FOREIGN KEY (vault_entry_id) REFERENCES public.secret_vault_entries(id) ON DELETE RESTRICT;


--
-- Name: whatsapp_sessions whatsapp_sessions_channel_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_sessions
    ADD CONSTRAINT whatsapp_sessions_channel_id_fkey FOREIGN KEY (channel_id) REFERENCES public.whatsapp_channels(id) ON DELETE CASCADE;


--
-- Name: whatsapp_sessions whatsapp_sessions_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_sessions
    ADD CONSTRAINT whatsapp_sessions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: whatsapp_templates whatsapp_templates_channel_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_templates
    ADD CONSTRAINT whatsapp_templates_channel_id_fkey FOREIGN KEY (channel_id) REFERENCES public.whatsapp_channels(id) ON DELETE CASCADE;


--
-- Name: whatsapp_templates whatsapp_templates_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_templates
    ADD CONSTRAINT whatsapp_templates_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_delegation_rules; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agent_delegation_rules ENABLE ROW LEVEL SECURITY;

--
-- Name: agent_delegation_rules agent_delegation_rules_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agent_delegation_rules_tenant_isolation ON public.agent_delegation_rules USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: agent_execution_runs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agent_execution_runs ENABLE ROW LEVEL SECURITY;

--
-- Name: agent_execution_runs agent_execution_runs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agent_execution_runs_tenant_isolation ON public.agent_execution_runs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: agent_execution_steps; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agent_execution_steps ENABLE ROW LEVEL SECURITY;

--
-- Name: agent_execution_steps agent_execution_steps_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agent_execution_steps_tenant_isolation ON public.agent_execution_steps USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: agent_knowledge_bases; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agent_knowledge_bases ENABLE ROW LEVEL SECURITY;

--
-- Name: agent_knowledge_bases agent_knowledge_bases_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agent_knowledge_bases_tenant_isolation ON public.agent_knowledge_bases USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: agent_routines; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agent_routines ENABLE ROW LEVEL SECURITY;

--
-- Name: agent_routines agent_routines_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agent_routines_tenant_isolation ON public.agent_routines USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: agent_run_logs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agent_run_logs ENABLE ROW LEVEL SECURITY;

--
-- Name: agent_run_logs agent_run_logs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agent_run_logs_tenant_isolation ON public.agent_run_logs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: agent_schedule_configs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agent_schedule_configs ENABLE ROW LEVEL SECURITY;

--
-- Name: agent_schedule_configs agent_schedule_configs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agent_schedule_configs_tenant_isolation ON public.agent_schedule_configs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: agent_tools; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agent_tools ENABLE ROW LEVEL SECURITY;

--
-- Name: agent_tools agent_tools_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agent_tools_tenant_isolation ON public.agent_tools USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: agent_versions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agent_versions ENABLE ROW LEVEL SECURITY;

--
-- Name: agent_versions agent_versions_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agent_versions_tenant_isolation ON public.agent_versions USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: agents; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.agents ENABLE ROW LEVEL SECURITY;

--
-- Name: agents agents_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY agents_tenant_isolation ON public.agents USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: ai_model_configs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.ai_model_configs ENABLE ROW LEVEL SECURITY;

--
-- Name: ai_model_configs ai_model_configs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY ai_model_configs_tenant_isolation ON public.ai_model_configs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: api_connections; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.api_connections ENABLE ROW LEVEL SECURITY;

--
-- Name: api_connections api_connections_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY api_connections_tenant_isolation ON public.api_connections USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: api_request_logs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.api_request_logs ENABLE ROW LEVEL SECURITY;

--
-- Name: api_request_logs api_request_logs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY api_request_logs_tenant_isolation ON public.api_request_logs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: api_tools; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.api_tools ENABLE ROW LEVEL SECURITY;

--
-- Name: api_tools api_tools_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY api_tools_tenant_isolation ON public.api_tools USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: approval_requests; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.approval_requests ENABLE ROW LEVEL SECURITY;

--
-- Name: approval_requests approval_requests_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY approval_requests_tenant_isolation ON public.approval_requests USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: audit_logs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;

--
-- Name: audit_logs audit_logs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY audit_logs_tenant_isolation ON public.audit_logs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: broadcast_campaigns; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.broadcast_campaigns ENABLE ROW LEVEL SECURITY;

--
-- Name: broadcast_campaigns broadcast_campaigns_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY broadcast_campaigns_tenant_isolation ON public.broadcast_campaigns USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: broadcast_offers; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.broadcast_offers ENABLE ROW LEVEL SECURITY;

--
-- Name: broadcast_offers broadcast_offers_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY broadcast_offers_tenant_isolation ON public.broadcast_offers USING (((current_setting('app.current_tenant_id'::text, true) IS NULL) OR (current_setting('app.current_tenant_id'::text, true) = ''::text) OR (current_setting('app.current_tenant_id'::text, true) = 'superuser'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))));


--
-- Name: business_blueprints; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.business_blueprints ENABLE ROW LEVEL SECURITY;

--
-- Name: business_blueprints business_blueprints_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY business_blueprints_tenant_isolation ON public.business_blueprints USING (((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)));


--
-- Name: business_invoices; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.business_invoices ENABLE ROW LEVEL SECURITY;

--
-- Name: business_invoices business_invoices_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY business_invoices_tenant_isolation ON public.business_invoices USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: business_rules; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.business_rules ENABLE ROW LEVEL SECURITY;

--
-- Name: business_rules business_rules_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY business_rules_tenant_isolation ON public.business_rules USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: capability_matrix; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.capability_matrix ENABLE ROW LEVEL SECURITY;

--
-- Name: capability_matrix capability_matrix_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY capability_matrix_tenant_isolation ON public.capability_matrix USING (((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)));


--
-- Name: catalog_items; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.catalog_items ENABLE ROW LEVEL SECURITY;

--
-- Name: catalog_items catalog_items_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY catalog_items_tenant_isolation ON public.catalog_items USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: channel_outbox; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.channel_outbox ENABLE ROW LEVEL SECURITY;

--
-- Name: channel_outbox channel_outbox_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY channel_outbox_tenant_isolation ON public.channel_outbox USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: contacts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.contacts ENABLE ROW LEVEL SECURITY;

--
-- Name: contacts contacts_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY contacts_tenant_isolation ON public.contacts USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: conversation_feedback; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.conversation_feedback ENABLE ROW LEVEL SECURITY;

--
-- Name: conversation_feedback conversation_feedback_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY conversation_feedback_tenant_isolation ON public.conversation_feedback USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))));


--
-- Name: conversations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.conversations ENABLE ROW LEVEL SECURITY;

--
-- Name: conversations conversations_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY conversations_tenant_isolation ON public.conversations USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: cost_ledger_entries; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.cost_ledger_entries ENABLE ROW LEVEL SECURITY;

--
-- Name: cost_ledger_entries cost_ledger_entries_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY cost_ledger_entries_tenant_isolation ON public.cost_ledger_entries USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: customer_profiles; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.customer_profiles ENABLE ROW LEVEL SECURITY;

--
-- Name: customer_profiles customer_profiles_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY customer_profiles_tenant_isolation ON public.customer_profiles USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: document_chunks; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY;

--
-- Name: document_chunks document_chunks_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY document_chunks_tenant_isolation ON public.document_chunks USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: documents; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;

--
-- Name: documents documents_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY documents_tenant_isolation ON public.documents USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: email_delivery_logs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.email_delivery_logs ENABLE ROW LEVEL SECURITY;

--
-- Name: email_delivery_logs email_delivery_logs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY email_delivery_logs_tenant_isolation ON public.email_delivery_logs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))));


--
-- Name: email_drafts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.email_drafts ENABLE ROW LEVEL SECURITY;

--
-- Name: email_drafts email_drafts_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY email_drafts_tenant_isolation ON public.email_drafts USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: eval_suites; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.eval_suites ENABLE ROW LEVEL SECURITY;

--
-- Name: eval_suites eval_suites_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY eval_suites_tenant_isolation ON public.eval_suites USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: flow_runs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.flow_runs ENABLE ROW LEVEL SECURITY;

--
-- Name: flow_runs flow_runs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY flow_runs_tenant_isolation ON public.flow_runs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: flows; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.flows ENABLE ROW LEVEL SECURITY;

--
-- Name: flows flows_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY flows_tenant_isolation ON public.flows USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: generated_files; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.generated_files ENABLE ROW LEVEL SECURITY;

--
-- Name: generated_files generated_files_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY generated_files_tenant_isolation ON public.generated_files USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: growth_campaign_links; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.growth_campaign_links ENABLE ROW LEVEL SECURITY;

--
-- Name: growth_campaign_links growth_campaign_links_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY growth_campaign_links_tenant_isolation ON public.growth_campaign_links USING (((current_setting('app.current_tenant_id'::text, true) IS NULL) OR (current_setting('app.current_tenant_id'::text, true) = ''::text) OR (current_setting('app.current_tenant_id'::text, true) = 'superuser'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))));


--
-- Name: ingestion_jobs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.ingestion_jobs ENABLE ROW LEVEL SECURITY;

--
-- Name: ingestion_jobs ingestion_jobs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY ingestion_jobs_tenant_isolation ON public.ingestion_jobs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: knowledge_bases; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.knowledge_bases ENABLE ROW LEVEL SECURITY;

--
-- Name: knowledge_bases knowledge_bases_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY knowledge_bases_tenant_isolation ON public.knowledge_bases USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: knowledge_gaps; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.knowledge_gaps ENABLE ROW LEVEL SECURITY;

--
-- Name: knowledge_gaps knowledge_gaps_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY knowledge_gaps_tenant_isolation ON public.knowledge_gaps USING (((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)));


--
-- Name: lead_records; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.lead_records ENABLE ROW LEVEL SECURITY;

--
-- Name: lead_records lead_records_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY lead_records_tenant_isolation ON public.lead_records USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: login_logs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.login_logs ENABLE ROW LEVEL SECURITY;

--
-- Name: login_logs login_logs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY login_logs_tenant_isolation ON public.login_logs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: mcp_connections; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.mcp_connections ENABLE ROW LEVEL SECURITY;

--
-- Name: mcp_connections mcp_connections_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY mcp_connections_tenant_isolation ON public.mcp_connections USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: mcp_execution_logs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.mcp_execution_logs ENABLE ROW LEVEL SECURITY;

--
-- Name: mcp_execution_logs mcp_execution_logs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY mcp_execution_logs_tenant_isolation ON public.mcp_execution_logs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: messages; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.messages ENABLE ROW LEVEL SECURITY;

--
-- Name: messages messages_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY messages_tenant_isolation ON public.messages USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: metered_invoices; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.metered_invoices ENABLE ROW LEVEL SECURITY;

--
-- Name: metered_invoices metered_invoices_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY metered_invoices_tenant_isolation ON public.metered_invoices USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))));


--
-- Name: payment_gateway_configs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payment_gateway_configs ENABLE ROW LEVEL SECURITY;

--
-- Name: payment_gateway_configs payment_gateway_configs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY payment_gateway_configs_tenant_isolation ON public.payment_gateway_configs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: payment_links; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payment_links ENABLE ROW LEVEL SECURITY;

--
-- Name: payment_links payment_links_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY payment_links_tenant_isolation ON public.payment_links USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: platform_incidents; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.platform_incidents ENABLE ROW LEVEL SECURITY;

--
-- Name: platform_incidents platform_incidents_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY platform_incidents_tenant_isolation ON public.platform_incidents USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: quotation_line_items; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.quotation_line_items ENABLE ROW LEVEL SECURITY;

--
-- Name: quotation_line_items quotation_line_items_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY quotation_line_items_tenant_isolation ON public.quotation_line_items USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: quotations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.quotations ENABLE ROW LEVEL SECURITY;

--
-- Name: quotations quotations_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY quotations_tenant_isolation ON public.quotations USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: secret_vault_entries; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.secret_vault_entries ENABLE ROW LEVEL SECURITY;

--
-- Name: secret_vault_entries secret_vault_entries_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY secret_vault_entries_tenant_isolation ON public.secret_vault_entries USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: setup_actions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.setup_actions ENABLE ROW LEVEL SECURITY;

--
-- Name: setup_actions setup_actions_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY setup_actions_tenant_isolation ON public.setup_actions USING (((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)));


--
-- Name: setup_plans; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.setup_plans ENABLE ROW LEVEL SECURITY;

--
-- Name: setup_plans setup_plans_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY setup_plans_tenant_isolation ON public.setup_plans USING (((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)));


--
-- Name: setup_questions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.setup_questions ENABLE ROW LEVEL SECURITY;

--
-- Name: setup_questions setup_questions_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY setup_questions_tenant_isolation ON public.setup_questions USING (((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)));


--
-- Name: social_channel_configs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.social_channel_configs ENABLE ROW LEVEL SECURITY;

--
-- Name: social_channel_configs social_channel_configs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY social_channel_configs_tenant_isolation ON public.social_channel_configs USING (((current_setting('app.current_tenant_id'::text, true) IS NULL) OR (current_setting('app.current_tenant_id'::text, true) = ''::text) OR (current_setting('app.current_tenant_id'::text, true) = 'superuser'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))));


--
-- Name: tenant_api_keys; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tenant_api_keys ENABLE ROW LEVEL SECURITY;

--
-- Name: tenant_api_keys tenant_api_keys_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_api_keys_tenant_isolation ON public.tenant_api_keys USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: tenant_control_configs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tenant_control_configs ENABLE ROW LEVEL SECURITY;

--
-- Name: tenant_control_configs tenant_control_configs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_control_configs_tenant_isolation ON public.tenant_control_configs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: tenant_email_configs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tenant_email_configs ENABLE ROW LEVEL SECURITY;

--
-- Name: tenant_email_configs tenant_email_configs_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_email_configs_tenant_isolation ON public.tenant_email_configs USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))));


--
-- Name: tenant_memberships; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tenant_memberships ENABLE ROW LEVEL SECURITY;

--
-- Name: tenant_memberships tenant_memberships_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_memberships_tenant_isolation ON public.tenant_memberships USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: tenant_plugins; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tenant_plugins ENABLE ROW LEVEL SECURITY;

--
-- Name: tenant_plugins tenant_plugins_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_plugins_tenant_isolation ON public.tenant_plugins USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: tenant_roles; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tenant_roles ENABLE ROW LEVEL SECURITY;

--
-- Name: tenant_roles tenant_roles_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_roles_tenant_isolation ON public.tenant_roles USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((tenant_id IS NULL) AND (template_public = true) AND (is_active = true)) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: tenant_setup_locks; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tenant_setup_locks ENABLE ROW LEVEL SECURITY;

--
-- Name: tenant_setup_locks tenant_setup_locks_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_setup_locks_tenant_isolation ON public.tenant_setup_locks USING (((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)));


--
-- Name: tenant_usage_quotas; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tenant_usage_quotas ENABLE ROW LEVEL SECURITY;

--
-- Name: tenant_usage_quotas tenant_usage_quotas_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_usage_quotas_tenant_isolation ON public.tenant_usage_quotas USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: tool_executions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tool_executions ENABLE ROW LEVEL SECURITY;

--
-- Name: tool_executions tool_executions_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tool_executions_tenant_isolation ON public.tool_executions USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: tool_idempotency_records; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tool_idempotency_records ENABLE ROW LEVEL SECURITY;

--
-- Name: tool_idempotency_records tool_idempotency_records_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tool_idempotency_records_tenant_isolation ON public.tool_idempotency_records USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: voice_calls; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.voice_calls ENABLE ROW LEVEL SECURITY;

--
-- Name: voice_calls voice_calls_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY voice_calls_tenant_isolation ON public.voice_calls USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: voice_channels; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.voice_channels ENABLE ROW LEVEL SECURITY;

--
-- Name: voice_channels voice_channels_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY voice_channels_tenant_isolation ON public.voice_channels USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: wallet_accounts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.wallet_accounts ENABLE ROW LEVEL SECURITY;

--
-- Name: wallet_accounts wallet_accounts_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY wallet_accounts_tenant_isolation ON public.wallet_accounts USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: whatsapp_channels; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.whatsapp_channels ENABLE ROW LEVEL SECURITY;

--
-- Name: whatsapp_channels whatsapp_channels_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY whatsapp_channels_tenant_isolation ON public.whatsapp_channels USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: whatsapp_sessions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.whatsapp_sessions ENABLE ROW LEVEL SECURITY;

--
-- Name: whatsapp_sessions whatsapp_sessions_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY whatsapp_sessions_tenant_isolation ON public.whatsapp_sessions USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- Name: whatsapp_templates; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.whatsapp_templates ENABLE ROW LEVEL SECURITY;

--
-- Name: whatsapp_templates whatsapp_templates_tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY whatsapp_templates_tenant_isolation ON public.whatsapp_templates USING (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true))))) WITH CHECK (((current_setting('app.is_superadmin'::text, true) = 'true'::text) OR ((NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text) IS NOT NULL) AND ((tenant_id)::text = current_setting('app.current_tenant_id'::text, true)))));


--
-- PostgreSQL database dump complete
--

\unrestrict T3IHAfD7RnGemuUhHeUmAaiXYRWLXCClh96IvjXv7UcoZYTKvH3jbtzS78Z326h

