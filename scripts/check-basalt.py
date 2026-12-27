"""Comprueba el diálogo estructurado del modelo activo sin producir un episodio."""
from noticias.adapters.llm import make_model
from noticias.config import load_config
from noticias.services.podcast import script_schema


def main():
    config = load_config("config.toml")["model"]
    if config["provider"] != "basalt":
        raise SystemExit("El proveedor activo debe ser Basalt")
    model = make_model(config)
    schema = script_schema([{"id": "Ana"}, {"id": "Luis"}], "context", 3, ["S1"], [])
    try:
        result = model.generate(
            "Escribe dos intervenciones breves en español, una por locutor, con fuente S1.",
            {"S1": "En el ensayo se revisaron diez documentos."}, schema)
        lines = result["lines"]
        if not 2 <= len(lines) <= 3 or any(line["source_ids"] != ["S1"] for line in lines):
            raise ValueError("Diálogo o citas inválidos")
    finally:
        model.release()
    print(f"Diálogo con referencias válido para {model.name}. Modelo liberado.")


if __name__ == "__main__":
    main()
