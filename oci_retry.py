import os
import sys
import oci

# Leer credenciales desde variables de entorno
user = os.environ["OCI_USER_OCID"]
fingerprint = os.environ["OCI_FINGERPRINT"]
tenancy = os.environ["OCI_TENANCY_OCID"]
region = os.environ["OCI_REGION"]
key_content = os.environ["OCI_PRIVATE_KEY"].replace("\\n", "\n")
subnet_id = os.environ["OCI_SUBNET_ID"]
image_id = os.environ["OCI_IMAGE_ID"]
ssh_public_key = os.environ["SSH_PUBLIC_KEY"]

# Lista de ADs (usa el prefijo real de tu región: en Chicago suele ser eGEN o similar)
ads = [a.strip() for a in os.environ["OCI_AD"].split(",") if a.strip()]

config = {
    "user": user,
    "fingerprint": fingerprint,
    "tenancy": tenancy,
    "region": region,
    "key_content": key_content,
}

signer = oci.Signer(**config)
compute = oci.core.ComputeClient(config, signer=signer)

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
        print(f"✅ Instancia creada: {resp.data.id}")
        sys.exit(0)
    except oci.exceptions.ServiceError as e:
        print(f"Error en {ad}: {e.status} - {e.message}")
        if "Out of host capacity" not in str(e.message) and e.status != 500:
            print("❌ Error real, deteniendo.")
            sys.exit(1)
    except Exception as e:
        print(f"Error inesperado en {ad}: {e}")
        sys.exit(1)

print("⚠️ Capacidad agotada en todos los ADs, el workflow reintentará en el próximo ciclo.")
sys.exit(0)