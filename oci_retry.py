import os
import sys
import oci

user = os.environ["OCI_USER_OCID"]
fingerprint = os.environ["OCI_FINGERPRINT"]
tenancy = os.environ["OCI_TENANCY_OCID"]
region = os.environ["OCI_REGION"]
key_content = os.environ["OCI_PRIVATE_KEY"].replace("\\n", "\n")
ssh_public_key = os.environ["SSH_PUBLIC_KEY"]

ads = [a.strip() for a in os.environ["OCI_AD"].split(",") if a.strip()]

# Firmador: SIN region
signer = oci.Signer(
    tenancy=tenancy,
    user=user,
    fingerprint=fingerprint,
    private_key_content=key_content,
)

# Config para clientes: CON region
client_config = {
    "region": region,
    "user": user,
    "fingerprint": fingerprint,
    "tenancy": tenancy,
    "key_content": key_content,
}

compute = oci.core.ComputeClient(client_config, signer=signer)
network = oci.core.VirtualNetworkClient(client_config, signer=signer)

subnets = network.list_subnets(compartment_id=tenancy).data
public_subnet = next((s for s in subnets if not s.prohibit_public_ip_on_vnic), None)
if not public_subnet:
    print("No se encontró subnet pública")
    sys.exit(1)
subnet_id = public_subnet.id
print(f"Subnet encontrada: {subnet_id}")

images = compute.list_images(
    compartment_id=tenancy,
    operating_system="Oracle Linux",
    operating_system_version="9",
    shape="VM.Standard.A1.Flex",
).data

arm_images = [i for i in images if "aarch64" in (i.display_name or "").lower()]
if not arm_images:
    print("No se encontró imagen ARM")
    sys.exit(1)
image_id = sorted(arm_images, key=lambda i: i.time_created, reverse=True)[0].id
print(f"Imagen encontrada: {image_id}")

shape = "VM.Standard.A1.Flex"
ocpus = int(os.environ.get("OCPUS", "2"))
memory = int(os.environ.get("MEMORY_GB", "12"))

for ad in ads:
    try:
        print(f"Intentando en {ad}...")
        details = oci.core.models.LaunchInstanceDetails(
            compartment_id=tenancy,
            availability_domain=ad,
            display_name="bitsol",
            shape=shape,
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
        print(f"Instancia creada: {resp.data.id}")
        sys.exit(0)
    except oci.exceptions.ServiceError as e:
        print(f"Error en {ad}: {e.status} - {e.message}")
        if "Out of host capacity" not in str(e.message) and e.status != 500:
            print("Error real, deteniendo.")
            sys.exit(1)
    except Exception as e:
        print(f"Error inesperado en {ad}: {e}")
        sys.exit(1)

print("Capacidad agotada en todos los ADs, reintentando en el próximo ciclo.")
sys.exit(0)