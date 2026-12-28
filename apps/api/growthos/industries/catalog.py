"""Industries that need configuration only. Add one here to support a new kind of client."""
from growthos.industries.base import Industry, Segment, register

B, C = "b2b", "b2c"
NEED = ("requirement", "What are you looking for?", "உங்களுக்கு என்ன தேவை?")
WHEN = ("timeline", "When would you like to start?", "எப்போது தொடங்க விரும்புகிறீர்கள்?")

register(Industry(
    key="local_services", label="Local service business",
    segments=(
        Segment("offices", "Offices", B, "corporate office", ("Office Manager", "Admin Manager"),
                ("Unreliable vendors", "No single point of contact"), 0.6),
        Segment("retail", "Shops and showrooms", B, "showroom", ("Owner", "Store Manager"), ("Tight schedules",), 0.55),
        Segment("households", "Households", C, "", (), ("Hard to find someone dependable",), 0.7),
    ),
    keywords=("service near me", "home service", "repair service"), qualifying=(NEED, WHEN)))

register(Industry(
    key="real_estate", label="Real estate agency",
    segments=(
        Segment("employers", "Employers relocating staff", B, "IT company", ("HR Head", "Admin Head"),
                ("Staff housing takes up HR time",), 0.6),
        Segment("first_buyers", "First-time home buyers", C, "", (), ("Unclear total cost", "Loan paperwork"), 0.8),
        Segment("investors", "Property investors", C, "", (), ("Finding reliable rental yield",), 0.7),
    ),
    keywords=("flats for sale", "2 bhk apartment", "plots for sale", "property agent"),
    qualifying=(("requirement", "Which area and property size are you looking for?", "எந்த பகுதி, எவ்வளவு அளவு?"),
                ("budget", "What budget are you working with?", "உங்கள் பட்ஜெட் என்ன?"), WHEN),
    appointment_label="Property viewing", appointment_label_ta="வீடு பார்வையிடல்"))

register(Industry(
    key="interior_design", label="Interior design studio",
    segments=(
        Segment("builders", "Builders and developers", B, "real estate developer", ("Project Head",),
                ("Handover delays",), 0.75),
        Segment("cafes", "Cafes and restaurants", B, "restaurant", ("Owner",), ("Dated interiors",), 0.65),
        Segment("new_home", "New home owners", C, "", (), ("Budget overruns", "Choosing materials"), 0.85),
    ),
    keywords=("interior designers", "modular kitchen", "home interior cost"),
    qualifying=(("requirement", "Which rooms would you like designed?", "எந்த அறைகளை வடிவமைக்க வேண்டும்?"),
                ("budget", "Do you have a budget range in mind?", "உங்கள் பட்ஜெட் என்ன?"), WHEN),
    appointment_label="Design consultation", appointment_label_ta="வடிவமைப்பு ஆலோசனை"))

register(Industry(
    key="gym", label="Gym or fitness studio",
    segments=(
        Segment("corporate", "Companies offering wellness benefits", B, "IT company", ("HR Manager",),
                ("Low use of wellness benefits",), 0.7),
        Segment("beginners", "People starting out", C, "", (), ("Not sure where to begin",), 0.8),
    ),
    keywords=("gym near me", "personal trainer", "weight loss program"),
    qualifying=(("requirement", "What is your main fitness goal?", "உங்கள் உடற்பயிற்சி இலக்கு என்ன?"), WHEN),
    appointment_label="Trial session", appointment_label_ta="சோதனை அமர்வு"))

register(Industry(
    key="clinic", label="Clinic",
    segments=(
        Segment("employers", "Employers needing health checks", B, "manufacturing company", ("HR Manager",),
                ("Annual health check logistics",), 0.75),
        Segment("families", "Local families", C, "", (), ("Long waits",), 0.75),
    ),
    # Health details are sensitive, so the assistant only asks which service is wanted.
    keywords=("clinic near me", "health check up", "family doctor"),
    qualifying=(("requirement", "Which service would you like to book?", "எந்த சேவை தேவை?"), WHEN),
    appointment_label="Appointment", appointment_label_ta="சந்திப்பு", appointment_minutes=30))

register(Industry(
    key="education", label="Educational institute",
    segments=(
        Segment("schools", "Schools", B, "school", ("Principal",), ("After-school programmes",), 0.7),
        Segment("parents", "Parents and students", C, "", (), ("Choosing the right course",), 0.8),
    ),
    keywords=("coaching centre", "tuition classes", "entrance exam coaching"),
    qualifying=(("requirement", "Which course or class are you interested in?", "எந்த பாடநெறி வேண்டும்?"), WHEN),
    appointment_label="Counselling session", appointment_label_ta="ஆலோசனை அமர்வு"))
