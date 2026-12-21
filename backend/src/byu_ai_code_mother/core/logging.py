import logging


def configure_logging(debug: bool) -> None:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    logging.getLogger("byu_ai_code_mother").setLevel(logging.DEBUG if debug else logging.INFO)
