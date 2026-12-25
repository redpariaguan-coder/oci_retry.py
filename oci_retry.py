import os
import sys
import time
import random
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import oci


def start_dummy_http():
    port = int(os.environ.get("PORT", "8080"))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"HTTP dummy escuchando en puerto {port}", flush=True)


start_dummy_http()

user = os.environ["OCI_USER_OCID"].strip()
fingerprint = os.environ["OCI_FINGERPRINT"].strip()
tenancy = os.environ["OCI_TENANCY_OCID"].strip()
region = os.environ.get("OCI_REGION", "us-chicago-1").strip() or "us-chicago-1"
key_content = os.environ["OCI_PRIVATE_KEY"].replace("\\n", "\n").strip()
ssh_public_key = os.environ["SSH_PUBLIC_KEY"].strip()

if "BEGIN" not in key_content or "PRIVATE KEY" not in key_content:
    print("ERROR: OCI_PRIVATE_KEY no es una clave privada PEM valida.", flush=True)
    sys.exit(1)

ads_raw = os.environ.get("OCI_AD", "")
if "eGEN" in ads_raw:
    ads = [a.strip() for a in ads_raw.split(",") if a.strip()]
else:
    ads = [
        "eGEN:US-CHICAGO-1-AD-1",
        "eGEN:US-CHICAGO-1-AD-2",
        "eGEN:US-CHICAGO-1-AD-3",
    ]

key_path = os.path.join(tempfile.gettempdir(), "oci_key.pem")
with open(key_path, "w", encoding="utf-8") as f:
    f.write(key_content + "\n")
os.chmod(key_path, 0o600)

config = {
    "user": user,
    "fingerprint": fingerprint,
    "tenancy": tenancy,
    "region": region,
    "key_file": key_path,
}

compute = oci.core.ComputeClient(config)
network = oci.core.VirtualNetworkClient(config)


def ya_existe_instancia():
    try:
        insts = compute.list_instances(compartment_id=tenancy).data
        for i in insts:
            if (i.display_name or "").lower() == "bitsol" and i.lifecycle_state not in ("TERMINATED", "TERMINATING"):
                return i
    except Exception as e:
        print(f"Aviso comprobando instancias: {e}", flush=True)
    return None


existente = ya_existe_instancia()
if existente:
    print(f"Ya existe instancia 'bitsol': {existente.id} ({existente.lifecycle_state})", flush=True)
    sys.exit(0)

# Buscar subnet publica
subnets = network.list_subnets(compartment_id=tenancy).data
public_subnet = next((s for s in subnets if not s.prohibit_public_ip_on_vnic), None)
if not public_subnet and subnets:
    public_subnet = subnets[0]
if not public_subnet:
    print("ERROR: No se encontro subnet publica.", flush=True)
    sys.exit(1)

subnet_id = public_subnet.id
print(f"Subnet encontrada: {subnet_id}", flush=True)

# Buscar imagen ARM
images = compute.list_images(
    compartment_id=tenancy,
    shape="VM.Standard.A1.Flex",
    operating_system="Oracle Linux",
    operating_system_version="9",
    lifecycle_state="AVAILABLE",
).data

if not images:
    images = compute.list_images(
        compartment_id=tenancy,
        shape="VM.Standard.A1.Flex",
        lifecycle_state="AVAILABLE",
    ).data

if not images:
    print("ERROR: No se encontro imagen compatible con VM.Standard.A1.Flex.", flush=True)
    sys.exit(1)

image_id = sorted(images, key=lambda i: i.time_created, reverse=True)[0].id
print(f"Imagen encontrada: {image_id}", flush=True)

ocpus = int(os.environ.get("OCPUS", "2"))
memory = int(os.environ.get("MEMORY_GB", "12"))
interval = int(os.environ.get("RETRY_INTERVAL", "600"))

ronda = 0
while True:
    ronda += 1

    existente = ya_existe_instancia()
    if existente:
        print(f"Instancia detectada en ronda {ronda}: {existente.id}", flush=True)
        sys.exit(0)

    print(f"=== Ronda {ronda} ===", flush=True)
    pausar_ronda = False

    for ad in ads:
        try:
            print(f"Intentando en {ad}...", flush=True)
            details = oci.core.models.LaunchInstanceDetails(
                compartment_id=tenancy,
                availability_domain=ad,
                display_name="bitsol",
                shape="VM.Standard.A1.Flex",
                shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
                    ocpus=ocpus,
                    memory_in_gbs=memory,
                ),
                source_details=oci.core.models.InstanceSourceViaImageDetails(
                    source_type="image",
                    image_id=image_id,
                ),
                create_vnic_details=oci.core.models.CreateVnicDetails(
                    subnet_id=subnet_id,
                    assign_public_ip=True,
                ),
                metadata={"ssh_authorized_keys": ssh_public_key},
            )
            resp = compute.launch_instance(details)
            print(f"OK Instancia creada: {resp.data.id}", flush=True)
            sys.exit(0)

        except oci.exceptions.ServiceError as e:
            print(f"Error {ad}: {e.status} - {e.message}", flush=True)
            msg = str(e.message).lower()

            if e.status == 429:
                print("Limite de tasa (429). Pausando esta ronda para no saturar la API.", flush=True)
                pausar_ronda = True
                break

            if "capacity" in msg or "limit" in msg or e.status in (500, 502, 503, 504):
                time.sleep(20)
                continue

            print("Error real de configuracion/permisos. Deteniendo.", flush=True)
            sys.exit(1)

        except oci.exceptions.RequestException as e:
            print(f"Error de red en {ad}: {e}. Reintentando...", flush=True)
            time.sleep(20)
            continue

        except Exception as e:
            print(f"Error inesperado en {ad}: {type(e).__name__}: {e}", flush=True)
            sys.exit(1)

    espera = interval + random.randint(0, 60)
    if pausar_ronda:
        espera += 300
    print(f"Sin capacidad. Esperando {espera}s...", flush=True)
    time.sleep(espera)