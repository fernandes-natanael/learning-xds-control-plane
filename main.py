import json
import threading
import time
import uvicorn
from fastapi import FastAPI, Header, Request, Response

app = FastAPI()
DATA = {}
VERSION = 0


def cluster(name: str, addr: str, port:int):
    return {
        "@type": "type.googleapis.com/envoy.config.cluster.v3.Cluster",
        "name": name,
        "type" : "STATIC",
        "connect_timeout": "5s",
        "load_assignment": {
            "cluster_name": name,
            "endpoints": [
                {
                    "lb_endpoints":[
                        {
                            "endpoint": {
                                "address": {
                                    "socket_address": {
                                        "address": addr,
                                        "port_value": port
                                    }
                                }
                            }
                        }
                    ]
                }
            ]
        }

    },


def get_route_config(services): 
    virtual_hosts = []
    for service in services:
        if service["type"] != "service": continue
        routes = []
        for index, route in enumerate(service["routes"]):
            routes.append({
                "name": f"route-{index}",
                "match": route["match"],
                "route": { "cluster": service["name"] + "-cluster" }
            })
        virtual_hosts.append({
            "name": service["name"],
            "domains": service["domains"],
            "routes": routes
        })
    return {
        "@type": "type.googleapis.com/envoy.config.route.v3.RouteConfiguration",
        "name": "backends",
        "virtual_hosts": virtual_hosts
    }

def get_clusters(services):
    ret = []
    for service in services:
        if service["type"] != "service": continue # check if its ok here
        backend = service["backend"]
        ret.append(cluster(service["name"] + "-cluster", backend["addr"], backend["port"]))
    return ret


def get_listener(name: str, addr: str, port: int, route_config_name: str, controlplane:str):
    return {
        "@type": "type.googleapis.com/envoy.config.listener.v3.Listener",
        "name": name,
        "address": { "socket_address": { "address": addr, "port_value": port } },
        "filter_chains": [
            {
                "filters": [
                    {
                        "name": "http traffic",
                        "typed_config": {
                            "@type": "type.googleapis.com/envoy.extensions.filters.network.http_connection_manager.v3.HttpConnectionManager",
                            "stat_prefix": "backends",
                            "http_filters": [
                                {
                                    "name": "router",
                                    "typed_config": { "@type": "type.googleapis.com/envoy.extensions.filters.http.router.v3.Router" }
                                }
                            ],
                            "rds": {
                                "route_config_name": route_config_name,
                                "config_source": {
                                    "api_config_source": {
                                        "api_type": "REST",
                                        "cluster_names": [controlplane],
                                        "refresh_delay": "5s"
                                    }
                                }
                            } 
                        }
                    }
                ]
            }
        ]
    }



# Just to learning propose
def fake_fetch_external_data():
    with open("data.json") as f:
        data = json.load(f)
        return data


# Just to learning propose
def fetch_loop():
    global DATA, VERSION
    while True:
        new_data = fake_fetch_external_data()
        if new_data != DATA:
            print("New Data")
            DATA = new_data
            VERSION += 1
        time.sleep(5)


@app.get("/greeting")
def greet(name: str = "World"):
    return f"Hello {name}"

@app.post("/v3/discovery:{resource_type}")
async def resources(req: Request, resource_type: str, host=Header()):
    global VERSION
    req_json = await req.json()
    client_version = req_json.get("version_info", "unset")

    resources_mapping = {
        "clusters": get_clusters(DATA),
        "listeners": [
            get_listener(resource["name"], resource["addr"], resource["port"], resource["route_config"], host) 
            for resource in DATA 
            if resource["type"] != "service"
        ],
        "routes": get_route_config(DATA)
    }

    if not resource_type in resources_mapping:
        return Response("Unsuported resource type", media_type="text/plain", status_code=400)
    
    
    if str(VERSION) == client_version:
        return Response("", status_code=304) # nothing changed
    
    actual_resources = resources_mapping[resource_type]
    return { "version_info": str(VERSION), "resources": actual_resources}

if __name__ == "__main__":
    fetcher = threading.Thread(target=fetch_loop).start()
    uvicorn.run(app, port= 8050)