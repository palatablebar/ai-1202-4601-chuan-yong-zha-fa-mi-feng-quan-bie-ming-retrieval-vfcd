from typing import Sequence

from valvealias.gasket_lexicon.contracts import GasketParsedQuery
from valvealias.seal_catalog.contracts import GasketCatalogItem
from valvealias.marine_spec_gate.contracts import GasketVisibilitySnapshot
from valvealias.spare_matcher.contracts import GasketRecallResult
from valvealias.spare_matcher.dual_recall import vlv_execute_recall


class GasketRecallService:
    def retrieve_vlv_candidates(
        self,
        vlv_parsed: GasketParsedQuery,
        gasket_items: Sequence[GasketCatalogItem],
        vlv_vis: GasketVisibilitySnapshot,
        vlv_tzone: str = "",
        vlv_bscale: float = 1.0,
        vlv_sscale: float = 1.0,
    ) -> GasketRecallResult:
        vlv_vset = set(vlv_vis.vlv_visible_ids)
        vlv_vitems = [it for it in gasket_items if it.gasket_id in vlv_vset]
        return vlv_execute_recall(
            vlv_vis_items=vlv_vitems,
            vlv_qterms=vlv_parsed.vlv_terms,
            vlv_tzone=vlv_tzone,
            vlv_all_masked=vlv_vis.vlv_all_masked,
            vlv_mreason=vlv_vis.vlv_mask_reason,
            vlv_bscale=vlv_bscale,
            vlv_sscale=vlv_sscale,
        )
