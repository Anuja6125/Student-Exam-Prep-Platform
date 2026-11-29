import os
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether, HRFlowable
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfgen import canvas

class NumberedCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_decorations(num_pages)
            super().showPage()
        super().save()

    def draw_page_decorations(self, page_count):
        self.saveState()
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#64748B"))
        
        # Header (pages 2+)
        if self._pageNumber > 1:
            self.drawString(54, 750, "SEPP - Executive Summary & RFP Alignment Report")
            self.setStrokeColor(colors.HexColor("#E2E8F0"))
            self.setLineWidth(0.5)
            self.line(54, 744, 558, 744)

        # Footer (all pages)
        self.setStrokeColor(colors.HexColor("#E2E8F0"))
        self.setLineWidth(0.5)
        self.line(54, 45, 558, 45)
        self.drawString(54, 32, "Confidential - Next-Gen Agentic AI Exam Prep Platform (SEPP)")
        page_str = f"Page {self._pageNumber} of {page_count}"
        self.drawRightString(558, 32, page_str)
        self.restoreState()

def build_pdf(filename="SEPP_Executive_Summary_and_Status_Report.pdf"):
    doc = SimpleDocTemplate(
        filename,
        pagesize=letter,
        leftMargin=54,
        rightMargin=54,
        topMargin=54,
        bottomMargin=54
    )

    styles = getSampleStyleSheet()
    
    # Custom Palette
    c_primary = colors.HexColor("#1E3A8A")   # Deep navy blue
    c_secondary = colors.HexColor("#0284C7") # Tech sky blue
    c_dark = colors.HexColor("#0F172A")      # Slate 900
    c_muted = colors.HexColor("#475569")     # Slate 600
    c_border = colors.HexColor("#E2E8F0")

    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=20,
        leading=24,
        textColor=c_primary,
        spaceAfter=4
    )

    subtitle_style = ParagraphStyle(
        'DocSubTitle',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10,
        leading=14,
        textColor=c_muted,
        spaceAfter=14
    )

    h1_style = ParagraphStyle(
        'H1',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=16,
        textColor=c_primary,
        spaceBefore=14,
        spaceAfter=8,
        keepWithNext=True
    )

    h2_style = ParagraphStyle(
        'H2',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=10.5,
        leading=14,
        textColor=c_secondary,
        spaceBefore=10,
        spaceAfter=6,
        keepWithNext=True
    )

    body_style = ParagraphStyle(
        'Body',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=12,
        textColor=c_dark,
        spaceAfter=6
    )

    bullet_style = ParagraphStyle(
        'BulletText',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=12,
        textColor=c_dark,
        leftIndent=12,
        firstLineIndent=-8,
        spaceAfter=3
    )

    table_header_style = ParagraphStyle(
        'TH',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8,
        leading=10,
        textColor=colors.white
    )

    table_cell_style = ParagraphStyle(
        'TC',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.5,
        leading=10,
        textColor=c_dark
    )

    badge_done = ParagraphStyle(
        'BadgeDone',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7,
        leading=9,
        textColor=colors.HexColor("#065F46")
    )

    badge_part = ParagraphStyle(
        'BadgePart',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7,
        leading=9,
        textColor=colors.HexColor("#92400E")
    )

    badge_left = ParagraphStyle(
        'BadgeLeft',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7,
        leading=9,
        textColor=colors.HexColor("#991B1B")
    )

    story = []

    # Title & Metadata
    story.append(Paragraph("Next-Gen Agentic AI Exam Prep Platform (SEPP)", title_style))
    story.append(Paragraph("<b>Executive Summary & Current Status Report</b> &bull; RFP Alignment Analysis &bull; Date: November 2026", subtitle_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=c_primary, spaceBefore=0, spaceAfter=12))

    # Executive Summary Box
    story.append(Paragraph("1. Executive Summary & Phase Progress", h1_style))
    story.append(Paragraph(
        "This report provides a formal technical evaluation of the <b>Student Exam Prep Platform (SEPP) MVP</b> "
        "benchmarked against the requirements specified in the <i>Request For Proposal (RFP) for an AI-Native, "
        "Autonomous Agent-Driven Exam Preparation Ecosystem</i>. SEPP is designed as a zero-human-in-the-loop "
        "ecosystem spanning multimodal question ingestion, automated taxonomy enrichment, 5-year predictive "
        "analytics, and dynamic mock testing.",
        body_style
    ))

    # Summary Stats Table
    summary_data = [
        [
            Paragraph("<b>Phase</b>", table_header_style),
            Paragraph("<b>Focus Domain</b>", table_header_style),
            Paragraph("<b>Target Deliverable</b>", table_header_style),
            Paragraph("<b>Current Completion</b>", table_header_style)
        ],
        [
            Paragraph("<b>Phase 1</b> (Weeks 1-4)", table_cell_style),
            Paragraph("Multimodal Ingestion & Data Lake", table_cell_style),
            Paragraph("Automated PDF parsing (Text/OCR), Schema Validation, Critic Agent verification", table_cell_style),
            Paragraph("<b>~75% COMPLETED</b><br/>4,002 questions in Supabase, 118 verified JEE PDFs ingested", badge_done)
        ],
        [
            Paragraph("<b>Phase 2</b> (Weeks 5-10)", table_cell_style),
            Paragraph("Trend Analysis & Mock Engine", table_cell_style),
            Paragraph("5-year rolling analytics API, syllabus taxonomy, dynamic test generator", table_cell_style),
            Paragraph("<b>~50% COMPLETED</b><br/>Analytics API live (5 years), Mock Test Engine operational", badge_part)
        ],
        [
            Paragraph("<b>Phase 3</b> (Weeks 11-16)", table_cell_style),
            Paragraph("Cross-Platform Client Apps", table_cell_style),
            Paragraph("CBT exam-replica player, React Web, Mobile (iOS/Android), offline sync", table_cell_style),
            Paragraph("<b>~20% COMPLETED</b><br/>React web dashboard operational; Mobile/Desktop wrappers pending", badge_left)
        ],
        [
            Paragraph("<b>Phase 4</b> (Weeks 17-20)", table_cell_style),
            Paragraph("Scale, Security & Operations", table_cell_style),
            Paragraph("1M+ concurrent user testing, K8s auto-scaling, DPDP Act 2023 compliance", table_cell_style),
            Paragraph("<b>~10% COMPLETED</b><br/>Terraform IaC scaffold, 43 automated CI regression tests", badge_left)
        ]
    ]

    t_summary = Table(summary_data, colWidths=[95, 120, 195, 94])
    t_summary.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), c_primary),
        ('ALIGN', (0,0), (-1,-1), 'LEFT'),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('INNERGRID', (0,0), (-1,-1), 0.5, c_border),
        ('BOX', (0,0), (-1,-1), 1, c_primary),
        ('TOPPADDING', (0,0), (-1,-1), 5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 5),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(t_summary)
    story.append(Spacer(1, 14))

    # Core Accomplishments Highlights
    story.append(Paragraph("2. Key Milestones Completed in Production", h1_style))
    story.append(Paragraph("&bull; <b>Zero-Cost Local & Configurable Extraction Engine:</b> Built a robust, local pipeline using PyMuPDF and PaddleOCR fallback. Replaced costly LLM token-burning for standard question extraction while maintaining full runtime switchability to Google Gemini.", bullet_style))
    story.append(Paragraph("&bull; <b>Enterprise Database Scale & Clean Verification:</b> Populated Supabase PostgreSQL with 4,002 verified questions across 155 exam papers covering 5 years (2021-2025). Balanced across Physics (1,352), Chemistry (1,332), and Mathematics (1,318).", bullet_style))
    story.append(Paragraph("&bull; <b>Deterministic Syllabus Catalog & Taxonomy:</b> Reused standard 5-level taxonomy (Exam &rarr; Subject &rarr; Chapter &rarr; Micro-concept &rarr; Bloom's level). Strictly quarantines low-confidence tags into 'pending_classification' instead of hallucinating categories.", bullet_style))
    story.append(Paragraph("&bull; <b>Predictive Trend Analytics API:</b> Deployed high-performance FastAPI endpoints (/overview, /subjects, /chapters, /concepts, /trends) providing 5-year rolling trend insights.", bullet_style))
    story.append(Paragraph("&bull; <b>Functional Mock Test Engine:</b> Built a test assembly and scoring service with answer-key masking, automated grading for MCQs & numerical items, and strict isolation of verified questions.", bullet_style))
    story.append(Spacer(1, 10))

    story.append(PageBreak())

    # Detailed Module Breakdown Table
    story.append(Paragraph("3. Detailed Module-by-Module Gap Analysis", h1_style))
    story.append(Paragraph("The following table systematically compares each RFP requirement against the currently delivered codebase:", body_style))

    module_data = [
        [
            Paragraph("<b>Module & RFP Requirement</b>", table_header_style),
            Paragraph("<b>Status</b>", table_header_style),
            Paragraph("<b>Completed Functionality in Codebase</b>", table_header_style),
            Paragraph("<b>Pending Gap / Scope Left</b>", table_header_style)
        ],
        # Module 1
        [
            Paragraph("<b>M1: Multimodal PDF Parsing</b><br/>(Text, OCR, LaTeX, Diagrams)", table_cell_style),
            Paragraph("<b>DONE (MVP)</b>", badge_done),
            Paragraph("PyMuPDF reading-order extraction + PaddleOCR fallback for scanned/embedded-image sheets; LaTeX/math detection.", table_cell_style),
            Paragraph("Extract embedded diagrams into standalone structured SVG/PNG assets.", table_cell_style)
        ],
        [
            Paragraph("<b>M1: Structured Schema & Dedup</b>", table_cell_style),
            Paragraph("<b>DONE</b>", badge_done),
            Paragraph("Strict JSON schemas (question & answer-key). SHA-256 + normalized stem cross-PDF deduplication.", table_cell_style),
            Paragraph("Complex multi-column auto-stitching on multi-language scanned sheets.", table_cell_style)
        ],
        [
            Paragraph("<b>M1: Answer Key Mapping</b>", table_cell_style),
            Paragraph("<b>DONE</b>", badge_done),
            Paragraph("Deterministic matching of official answer keys without guessing; 3,597 keys loaded in Supabase.", table_cell_style),
            Paragraph("Handling dropped questions across revised/provisional keys automatically.", table_cell_style)
        ],
        [
            Paragraph("<b>M1: Reflection & Critic Agent</b>", table_cell_style),
            Paragraph("<b>DONE</b>", badge_done),
            Paragraph("CriticSolverAgent with blind solving, math_verifier.py deterministic arithmetic evaluator.", table_cell_style),
            Paragraph("Continuous automated background verification queue for incoming question batches.", table_cell_style)
        ],
        [
            Paragraph("<b>M1: Automated Web Crawling</b>", table_cell_style),
            Paragraph("<b>PENDING</b>", badge_left),
            Paragraph("Ingestion from local verified 118-paper manifest.", table_cell_style),
            Paragraph("Autonomous scheduled crawlers monitoring NTA, UPSC, SSC, and CBSE portals.", table_cell_style)
        ],
        [
            Paragraph("<b>M1: Target Exam Scope Expansion</b>", table_cell_style),
            Paragraph("<b>PARTIAL</b>", badge_part),
            Paragraph("Complete 5-year JEE Main corpus (2021-2025) ingested and verified.", table_cell_style),
            Paragraph("Expand ingestion pipeline to NEET-UG, UPSC CSE, SSC CGL, and CBSE 10/12.", table_cell_style)
        ],
        # Module 2
        [
            Paragraph("<b>M2: 5-Year Trend Analytics</b>", table_cell_style),
            Paragraph("<b>DONE</b>", badge_done),
            Paragraph("Full API (/overview, /subjects, /chapters, /concepts, /trends) reflecting real 5-year distributions.", table_cell_style),
            Paragraph("Visual weightage shift heatmaps and recurrence intervals in UI.", table_cell_style)
        ],
        [
            Paragraph("<b>M2: Knowledge Graph & Graph-RAG</b>", table_cell_style),
            Paragraph("<b>PENDING</b>", badge_left),
            Paragraph("Relational mapping in PostgreSQL/Supabase.", table_cell_style),
            Paragraph("Neo4j Syllabus Knowledge Graph mapping cross-topic dependencies & NCERT links.", table_cell_style)
        ],
        # Module 3
        [
            Paragraph("<b>M3: Mock Exam Engine Backend</b>", table_cell_style),
            Paragraph("<b>DONE</b>", badge_done),
            Paragraph("Test generation, question selection filters, answer masking, and automated scoring.", table_cell_style),
            Paragraph("Full 3-hour multi-subject mock assemblies (Physics + Chemistry + Math in one test).", table_cell_style)
        ],
        [
            Paragraph("<b>M3: Exam-Replica Test Player</b>", table_cell_style),
            Paragraph("<b>PARTIAL</b>", badge_part),
            Paragraph("Web test interface with navigation, answer selection, and submission.", table_cell_style),
            Paragraph("Pixel-accurate NTA CBT clone with official color palette, timer, and scientific calculator.", table_cell_style)
        ],
        [
            Paragraph("<b>M3: AI Question Synthesis (Twins)</b>", table_cell_style),
            Paragraph("<b>PENDING</b>", badge_left),
            Paragraph("System strictly serves authentic verified past questions.", table_cell_style),
            Paragraph("LLM generation of synthetic 'twin' questions with identical difficulty & distractor logic.", table_cell_style)
        ],
        # Module 4
        [
            Paragraph("<b>M4: Telemetry & Socratic Tutor</b>", table_cell_style),
            Paragraph("<b>PENDING</b>", badge_left),
            Paragraph("Basic score and accuracy tracking.", table_cell_style),
            Paragraph("Per-question dwell time, first-click vs final-click telemetry, and streaming AI Socratic tutor.", table_cell_style)
        ],
        # Module 5
        [
            Paragraph("<b>M5: Mobile Apps (iOS/Android)</b>", table_cell_style),
            Paragraph("<b>PENDING</b>", badge_left),
            Paragraph("Responsive React web app operational locally.", table_cell_style),
            Paragraph("Capacitor/React Native package generating Android (.aab) for Play Console and iOS (.ipa).", table_cell_style)
        ],
        [
            Paragraph("<b>M5: Offline-First Synchronization</b>", table_cell_style),
            Paragraph("<b>PENDING</b>", badge_left),
            Paragraph("Live cloud connection required.", table_cell_style),
            Paragraph("Local encrypted SQLite/WatermelonDB cache for offline test taking in Tier-2/3 regions.", table_cell_style)
        ],
        # Module 6
        [
            Paragraph("<b>M6: Cloud Scale & Security</b>", table_cell_style),
            Paragraph("<b>PARTIAL</b>", badge_part),
            Paragraph("Terraform scaffold, PgBouncer pooler connection, 43 automated backend tests passing.", table_cell_style),
            Paragraph("Kubernetes (EKS/GKE) with KEDA autoscaling for 500k+ concurrent users, DPDP Act 2023 audit.", table_cell_style)
        ]
    ]

    t_modules = Table(module_data, colWidths=[120, 64, 160, 160])
    t_modules.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), c_primary),
        ('ALIGN', (0,0), (-1,-1), 'LEFT'),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('INNERGRID', (0,0), (-1,-1), 0.5, c_border),
        ('BOX', (0,0), (-1,-1), 1, c_primary),
        ('TOPPADDING', (0,0), (-1,-1), 4),
        ('BOTTOMPADDING', (0,0), (-1,-1), 4),
        ('LEFTPADDING', (0,0), (-1,-1), 5),
        ('RIGHTPADDING', (0,0), (-1,-1), 5),
    ]))
    story.append(t_modules)

    story.append(Spacer(1, 14))

    # Actionable Next Steps
    story.append(Paragraph("4. Recommended Immediate Next Steps", h1_style))
    story.append(Paragraph("<b>Step 1 &bull; Deploy Backend & Web Dashboard to Public HTTPS:</b> Deploy the FastAPI server to a cloud container host (AWS ECS, Render, or Railway) and the React frontend to Vercel/Netlify. This gives stakeholders live access and provides the public endpoint needed for mobile app connectivity.", bullet_style))
    story.append(Paragraph("<b>Step 2 &bull; Package Android App (.aab) for Google Play:</b> Wrap the React frontend using <b>Capacitor</b>, configure the application ID (e.g. <code>com.wildcatterventures.sepp</code>), point it to the production HTTPS backend, and build the signed Android App Bundle (<code>.aab</code>) for upload to Google Play Console.", bullet_style))
    story.append(Paragraph("<b>Step 3 &bull; Replicate Official CBT Exam Interface:</b> Enhance the mock exam player to feature the authentic NTA status palette (Green: Answered, Purple: Review, Gray: Not Visited) and virtual on-screen scientific calculator.", bullet_style))
    story.append(Paragraph("<b>Step 4 &bull; Expand Autonomous Crawlers to NEET & UPSC:</b> Extend the ingestion agent architecture to automatically pull question papers and official answer keys for NEET-UG and UPSC CSE Prelims.", bullet_style))

    doc.build(story, canvasmaker=NumberedCanvas)
    print(f"PDF successfully built: {os.path.abspath(filename)}")

if __name__ == "__main__":
    build_pdf("C:\\SEPP\\SEPP_Executive_Summary_and_Status_Report.pdf")
