"""Cliente del verificador local, independiente del entorno de síntesis."""
import json
import subprocess


class QualityClient:
    def __init__(self, config, cwd, stderr=None):
        self.process = subprocess.Popen(
            [config["python"], "-m", "noticias.adapters.quality_worker", "--model", config["model"]],
            cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
            text=True, encoding="utf-8", bufsize=1)
        if not self._read().get("ready"):
            self.close()
            raise RuntimeError("No se pudo iniciar el verificador de audio")

    def _read(self):
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("El verificador de audio terminó inesperadamente")
        return json.loads(line)

    def evaluate(self, path, text, limits):
        self.process.stdin.write(json.dumps({"path": str(path), "text": text, "limits": limits},
                                             ensure_ascii=False) + "\n")
        self.process.stdin.flush()
        result = self._read()
        if result.get("error"):
            raise RuntimeError(result["error"])
        return result

    def close(self):
        self.process.stdin.close()
        self.process.wait()
        self.process.stdout.close()
