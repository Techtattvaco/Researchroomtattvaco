"""Versioned prompt templates. See prompts/base.py for the versioning rules."""

from prompts.base import PromptTemplate
from prompts.brief_support_check import BRIEF_SUPPORT_CHECK
from prompts.analyst_agent import ANALYST_AGENT
from prompts.claim_extraction import CLAIM_EXTRACTION
from prompts.copilot import COPILOT_ANSWER
from prompts.creative_ideation import CREATIVE_IDEATION
from prompts.discovery_agent import DISCOVERY_AGENT
from prompts.evidence_support import EVIDENCE_SUPPORT
from prompts.health_check import HEALTH_CHECK
from prompts.ideation_agent import IDEATION_AGENT
from prompts.reader_agent import READER_AGENT
from prompts.quote_extraction import QUOTE_EXTRACTION
from prompts.research_brief import RESEARCH_BRIEF
from prompts.research_plan import RESEARCH_PLAN
from prompts.scout_agent import SCOUT_AGENT
from prompts.writer_agent import WRITER_AGENT

REGISTRY: dict[str, PromptTemplate] = {t.name: t for t in (HEALTH_CHECK, RESEARCH_PLAN, CLAIM_EXTRACTION, EVIDENCE_SUPPORT, CREATIVE_IDEATION, SCOUT_AGENT, ANALYST_AGENT, COPILOT_ANSWER, DISCOVERY_AGENT, IDEATION_AGENT, READER_AGENT, WRITER_AGENT, RESEARCH_BRIEF, QUOTE_EXTRACTION, BRIEF_SUPPORT_CHECK)}

__all__ = ["PromptTemplate", "REGISTRY", "HEALTH_CHECK", "RESEARCH_PLAN", "CLAIM_EXTRACTION", "EVIDENCE_SUPPORT", "CREATIVE_IDEATION", "SCOUT_AGENT", "ANALYST_AGENT", "COPILOT_ANSWER", "DISCOVERY_AGENT", "IDEATION_AGENT", "READER_AGENT", "WRITER_AGENT", "RESEARCH_BRIEF", "QUOTE_EXTRACTION", "BRIEF_SUPPORT_CHECK"]
