"""Verify relationship traversal through the generated SDK's HTTP transport."""

from io import BytesIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import elabapi_python as ep
from urllib3.response import HTTPResponse

from elablink import Experiment, LinkGraph, Resource, build_link_graph


class RelationshipTests(unittest.TestCase):
    def setUp(self):
        config = ep.Configuration()
        config.host = "https://fixture.invalid/api/v2"
        sdk = ep.ApiClient(config)
        self.api = SimpleNamespace(experiments=ep.ExperimentsApi(sdk), items=ep.ItemsApi(sdk))
        self.root = ("experiments", 4)
        self.sample = ("items", 4)
        self.source = ("experiments", 2)
        self.instrument = ("items", 7)
        self.leaf = ("experiments", 10)
        self.records = {
            self.root: {
                "id": 4, "title": "Run",
                "experiments_links": [{"entityid": 4, "title": "Run"}],
                "items_links": [{"entityid": "4", "title": "Sample"}] * 2,
                "related_experiments_links": [{"entityid": 2, "title": "Preparation"}],
                "related_items_links": [
                    {"entityid": 4, "title": "Sample"}, {"entityid": 7, "title": "Fridge"},
                ],
            },
            self.sample: {
                "id": 4, "title": "Sample",
                "experiments_links": [{"entityid": 4, "title": "Run"}],
                "related_experiments_links": [
                    {"entityid": 4, "title": "Run"}, {"entityid": 10, "title": "Calibration"},
                ],
                "related_items_links": [{"entityid": 7, "title": "Fridge"}],
            },
            self.source: {
                "id": 2, "title": "Preparation",
                "experiments_links": [{"entityid": 4, "title": "Run"}],
            },
            self.instrument: {
                "id": 7, "title": "Fridge",
                "experiments_links": [{"entityid": 4, "title": "Run"}],
                "items_links": [{"entityid": 4, "title": "Sample"}],
                "related_experiments_links": [{"entityid": 10, "title": "Calibration"}],
            },
            self.leaf: {"id": 10, "title": "Calibration"},
        }
        self.calls = []
        transport = patch.object(sdk.rest_client.pool_manager, "request", side_effect=self.request)
        transport.start()
        self.addCleanup(transport.stop)

    def request(self, method, url, **options):
        self.assertEqual(method, "GET")
        kind, record_id = urlsplit(url).path.removeprefix("/api/v2/").split("/")
        key = (kind, int(record_id))
        self.calls.append(key)
        record = self.records.get(key)
        return HTTPResponse(
            body=BytesIO(json.dumps(record if record else {"message": "Access denied"}).encode()),
            status=200 if record else 403,
            headers={"Content-Type": "application/json"},
            preload_content=options.get("preload_content", True),
        )

    def test_one_hop_reads_only_root_and_preserves_four_link_directions(self):
        entity = Experiment(self.api, 4)
        entity._cache = {"title": "Old title", "items_links": []}
        graph = entity.link_graph()
        self.assertEqual(self.calls, [self.root])
        self.assertEqual(graph.root, self.root)
        self.assertEqual(graph.nodes, {
            self.root: "Run", self.sample: "Sample", self.source: "Preparation",
            self.instrument: "Fridge",
        })
        self.assertEqual(graph.edges, {
            (self.root, self.root), (self.root, self.sample), (self.sample, self.root),
            (self.source, self.root), (self.instrument, self.root),
        })
        self.assertEqual(graph.expanded, {self.root})

    def test_depth_handles_cycles_and_shared_neighbors_once(self):
        graph = Experiment(self.api, 4).link_graph(depth=2)
        expanded = {self.root, self.sample, self.source, self.instrument}
        self.assertCountEqual(self.calls, expanded)
        self.assertEqual(graph.expanded, expanded)
        self.assertEqual(graph.nodes[self.leaf], "Calibration")
        self.assertIn((self.leaf, self.sample), graph.edges)
        self.assertIn((self.leaf, self.instrument), graph.edges)
        self.assertIn((self.instrument, self.sample), graph.edges)
        self.calls.clear()
        whole = Experiment(self.api, 4).link_graph(depth=42)
        self.assertCountEqual(self.calls, self.records)
        self.assertEqual(whole.edges, graph.edges)

    def test_resource_root_depth_zero_and_empty_links(self):
        resource = Resource(self.api, 4)
        graph = resource.link_graph(depth=0)
        self.assertEqual(graph, LinkGraph(self.sample, {self.sample: "Sample"}))
        self.assertEqual(self.calls, [self.sample])
        self.records[self.sample] = {"id": 4, "title": "Renamed", "items_links": []}
        graph = resource.link_graph()
        self.assertEqual(graph, LinkGraph(self.sample, {self.sample: "Renamed"}, set(), {self.sample}))
        self.assertEqual(self.calls, [self.sample] * 2)

    def test_merge_adds_neighborhood_preserving_root_and_direction(self):
        graph = Experiment(self.api, 4).link_graph()
        self.records[self.sample]["title"] = "New sample"
        graph.merge(Resource(self.api, 4).link_graph())
        self.assertEqual(graph.root, self.root)
        self.assertEqual(graph.expanded, {self.root, self.sample})
        self.assertEqual(graph.nodes[self.sample], "New sample")
        self.assertIn((self.leaf, self.sample), graph.edges)
        self.assertIn((self.instrument, self.root), graph.edges)

    def test_invalid_args_and_permission_errors(self):
        for kind, record_id, depth in [
            ("teams", 1, 1), ("items", True, 1), ("items", -1, 1),
            ("items", 1, -1), ("items", 1, True), ("items", 1, 1.5),
        ]:
            with self.subTest(kind=kind, id=record_id, depth=depth), self.assertRaises(ValueError):
                build_link_graph(self.api, kind, record_id, depth=depth)
        self.assertEqual(self.calls, [])
        with self.assertRaises(ep.rest.ApiException) as caught:
            build_link_graph(self.api, "items", 900)
        self.assertEqual(caught.exception.status, 403)
        self.assertEqual(self.calls, [("items", 900)])
