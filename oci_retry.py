import os
import sys
import tempfile
import oci

user = os.environ["OCI_USER_OCID"].strip()
fingerprint = os.environ["OCI_FINGERPRINT"].strip()
tenancy = os.environ["OCI_TENANCY_OCID"].strip()
region = os.environ["OCI_REGION"].strip()
key_content = os.environ["OCI_PRIVATE_KEY"].replace("\\n", "\n").strip()
ssh_public_key = os.environ["SSH_PUBLIC_KEY"].strip()
ads = [a.strip() for a in os.environ["OCI_AD"].split(",") if a.strip()]

# Escribir clave privada a archivo temporal (evita errores de Signer con key_content)
key_path = os.path.join(tempfile.gettempdir(), "oci_key.pem")
with open(key_path, "w") as f:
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

# Buscar subnet pública
subnets = network.list_subnets(compartment_id=tenancy).data
public_subnet = next((s for s in subnets if not s.prohibit_public_ip_on_vnic), None)
if not public_subnet:
    print("ERROR: No se encontro subnet publica")
    sys.exit(1)
subnet_id = public_subnet.id
print(f"Subnet encontrada: {subnet_id}")

# Buscar imagen compatible con A1.Flex (ARM)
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
    print("ERROR: No se encontro imagen ARM")
    sys.exit(1)

image_id = sorted(images, key=lambda i: i.time_created, reverse=True)[0].id
print(f"Imagen encontrada: {image_id}")

ocpus = int(os.environ.get("OCPUS", "2"))
memory = int(os.environ.get("MEMORY_GB", "12"))

for ad in ads:
    try:
        print(f"Intentando en {ad}...")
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
        print(f"OK Instancia creada: {resp.data.id}")
        sys.exit(0)
    except oci.exceptions.ServiceError as e:
        print(f"Error en {ad}: {e.status} - {e.message}")
        if "capacity" not in str(e.message).lower() and e.status != 500:
            print("Error real, deteniendo.")
            sys.exit(1)
    except Exception as e:
        print(f"Error inesperado en {ad}: {e}")
        sys.exit(1)

print("Capacidad agotada en todos los ADs, reintentando en el proximo ciclo.")
sys.exit(0)