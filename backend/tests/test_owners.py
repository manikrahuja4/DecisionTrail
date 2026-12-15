"""Rule-based owner identification (proposal Table 4). Pure functions; no inference."""
from backend.app.owners import owner_for

PEOPLE = ["Sara", "Ahmed", "Hina", "Hamza"]


def turn(speaker, text):
    return {"speaker": speaker, "text": text}


def test_first_person_commitment_names_the_speaker():
    assert owner_for([turn("Ahmed", "I'll handle the migration.")], people=PEOPLE) == "Ahmed"
    assert owner_for([turn("Hina", "Leave it with me.")], people=PEOPLE) == "Hina"


def test_request_followed_by_acceptance_names_who_accepts():
    evidence = [turn("Sara", "Hina, that's yours, early March.")]
    assert owner_for(evidence, [turn("Hina", "Fine, the sixth works for me.")], PEOPLE) == "Hina"
    unnamed = [turn("Sara", "Can you take the release notes?")]
    assert owner_for(unnamed, [turn("Ahmed", "Sure.")], PEOPLE) == "Ahmed"


def test_third_person_names_the_person():
    assert owner_for([turn("Sara", "Hamza will do the testing.")], people=PEOPLE) == "Hamza"


def test_collective_or_vague_is_unassigned():
    assert owner_for([turn("Sara", "We'll sort it out next week.")], people=PEOPLE) is None
    assert owner_for([turn("Sara", "Someone should check the logs.")], people=PEOPLE) is None


def test_unknown_names_are_never_invented():
    assert owner_for([turn("Sara", "Bilal will do the testing.")], people=PEOPLE) is None
    assert owner_for([turn("Guest", "I'll handle it.")], people=PEOPLE) is None


def test_role_aliases_map_to_people():
    evidence = [turn("Project Manager", "The industrial designer will look at the battery.")]
    people = ["Project Manager", "Industrial Designer"]
    assert owner_for(evidence, people=people, aliases={"industrial designer": "Industrial Designer"}) == "Industrial Designer"
