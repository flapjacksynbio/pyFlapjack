"""Simulation scripts only write observations to fresh assays."""

from .flapjack import FlapjackError


class _AmbiguousStrain(FlapjackError):
    """Multiple visible strains match the simulation metadata."""


def simulation_strain(fj):
    """Reuse an exact match across all pages, or create the missing strain."""
    strains = fj.create("strain", confirm=False, name="Simulated strain",
                        description="Gompertz growth model")
    if len(strains) > 1:
        ids = ", ".join(map(str, strains.id))
        raise _AmbiguousStrain(f"Multiple exact matches for 'Simulated strain' (IDs: {ids}). "
                               "Check these records and resolve the ambiguity before retrying.")
    return strains


def prepare_run(fj, study_name, study_description, name, description):
    """Return fresh assay and resolved strain IDs, or None on cancellation."""
    name = name.strip()
    if not name:
        print("An assay name is required.")
        return None

    studies = fj.get("study", name=study_name, is_owner=True)
    if len(studies) > 1:
        print(f"Multiple owned studies named {study_name!r}. Resolve the ambiguity first.")
        return None
    if not studies.empty:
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

    # Resolve only after all cancellation prompts, before writing the destination.
    try:
        strain_id = simulation_strain(fj).id.item()
    except _AmbiguousStrain as error:
        print(error)
        return None
    if studies.empty:
        study_id = fj.insert("study", name=study_name, description=study_description,
                             public=False)["id"]
    # insert cannot return a reused assay, even if another run races the lookup.
    assay_id = fj.insert("assay", study=study_id, name=name, description=description,
                         machine="Simulator", temperature=37)["id"]
    return assay_id, strain_id
