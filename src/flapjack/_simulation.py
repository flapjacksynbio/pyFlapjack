"""Simulation scripts only write observations to fresh assays."""


def new_assay(fj, study_name, study_description, name, description):
    """Choose a fresh destination before creating any records. Return its ID or None."""
    name = name.strip()
    if not name:
        print("An assay name is required.")
        return None

    studies = fj.get("study", name=study_name, is_owner=True)
    if len(studies) > 1:
        print(f"Multiple owned studies named {study_name!r}. Resolve the ambiguity first.")
        return None
    if studies.empty:
        study_id = fj.insert("study", name=study_name, description=study_description,
                             public=False)["id"]
    else:
        study_id = studies.id.item()
        if not fj.get("assay", study=study_id, name=name).empty:
            try:
                answer = input(f"Assay {name!r} exists. Type yes to use a new name, "
                               "or press Enter to cancel: ")
                if answer != "yes":
                    return None
                name = input("New assay name: ").strip()
            except EOFError:
                return None
            if not name or not fj.get("assay", study=study_id, name=name).empty:
                print("Choose an unused assay name. Nothing was written.")
                return None

    # insert cannot return a reused assay, even if another run races the lookup.
    return fj.insert("assay", study=study_id, name=name, description=description,
                     machine="Simulator", temperature=37)["id"]
