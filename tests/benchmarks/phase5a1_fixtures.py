"""Create held-out evaluation material before changing narration production code."""
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

from tests.benchmarks.presenter_phase5 import panels, table, text
from tests.test_semantic_teaching_plan_phase3 import deck_bytes


def chart(deck, title, labels, series, kind):
    slide = text(deck, title)
    data = CategoryChartData()
    data.categories = labels
    for name, values in series:
        data.add_series(name, values)
    slide.shapes.add_chart(kind, Inches(1), Inches(2), Inches(7), Inches(4), data)


def decks():
    deck = Presentation()
    text(deck, "Welcome to the civic design studio", "The studio offers makers access to shared desks and booking support.")
    panels(deck, "Finding help", [("Bookings", ["The host manages room bookings."]),
                                  ("Equipment", ["The steward maintains the loan register."])])
    yield "onboarding", deck
    deck = Presentation()
    text(deck, "Leave requests", "Staff may request personal leave. Submit planned requests to the scheduling lead.",
         "If a request is awaiting approval, keep the original roster entry.")
    yield "human-resources", deck
    deck = Presentation()
    chart(deck, "Monthly reserves", ["April", "May", "June"], [("Reserve", [73, 85, 79])], XL_CHART_TYPE.LINE)
    yield "finance", deck
    deck = Presentation()
    table(deck, "Campaign reach", [("Campaign", "2024", "2025"), ("Posters", "800 people", "960 people"),
                                    ("Radio", "430 people", "510 people")])
    yield "marketing", deck
    deck = Presentation()
    text(deck, "Workshop trolley", "Inspect the locking pin each Friday. Record the inspection before returning the trolley.")
    yield "maintenance", deck
    deck = Presentation()
    table(deck, "Dispatch handoff", [("Station", "Duty", "Timing"), ("Staging", "Confirm the crate label", "Before loading"),
                                      ("Dispatch", "Record the carrier ID", "At pickup")])
    yield "warehouse", deck
    deck = Presentation()
    text(deck, "Types of reference books", "A gazetteer describes places. A glossary defines words used in a subject.")
    yield "education", deck
    deck = Presentation()
    text(deck, "Export a workspace", "1. Open the export panel.", "2. Select the workspace.", "3. Save the archive.")
    yield "software", deck
    deck = Presentation()
    panels(deck, "Desk lamp controls", [("Dial", ["The dial adjusts brightness."]),
                                         ("Button", ["The button switches between warm and cool light."])])
    yield "product-demo", deck
    deck = Presentation()
    text(deck, "Subscription support", "A billing specialist confirms the account category before the coordinator closes the request.")
    yield "support", deck
    deck = Presentation()
    chart(deck, "Seedling counts", ["Bed A", "Bed B", "Bed C"], [("Seedlings", [16, 23, 19])], XL_CHART_TYPE.COLUMN_CLUSTERED)
    text(deck, "Sampling record", "The observer notes the bed identifier and date before counting the seedlings.")
    yield "research", deck
    deck = Presentation()
    table(deck, "Project handoffs", [("Role", "Duty"), ("Coordinator", "Publishes the agenda."),
                                     ("Planner", "Records assigned milestones.")])
    yield "project-management", deck
    deck = Presentation()
    text(deck, "Venue safety", "Keep the exit aisle clear at all times. If the aisle becomes blocked, pause entry and inform the venue steward.")
    yield "safety", deck
    deck = Presentation()
    text(deck, "Returning archive keys", "Return the key to the registrar before leaving. The Key Register lists the assigned borrower.")
    yield "administration", deck
    deck = Presentation()
    text(deck, "Team notices", "Use the bulletin board for general notices. Direct schedule changes to the planning desk.")
    yield "business-communication", deck


if __name__ == "__main__":
    root = Path("output/presenter-v2/phase5a1/fixtures")
    root.mkdir(parents=True, exist_ok=True)
    for name, deck in decks():
        path = root / f"{name}.pptx"
        if not path.exists():
            path.write_bytes(deck_bytes(deck))
