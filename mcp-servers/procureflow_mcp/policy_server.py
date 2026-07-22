"""Versioned procurement policy MCP server."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import (
    APPROVER_ROLES,
    READ_ROLES,
    Credential,
    ErrorCode,
    HealthInput,
    Role,
    ToolResponse,
)
from .runtime import DomainFailure, ToolRuntime, response_dict

DEMO_POLICY_ID = UUID("30000000-0000-4000-8000-000000000001")


class CategoryPolicyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=100)
    organization_id: str = Field(min_length=1, max_length=100)
    as_of: date = Field(default_factory=date.today)


class BudgetAuthorityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=100)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")


class RequiredApproversInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    category: str = Field(min_length=1, max_length=100)


class ProcurementPolicyCheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    procurement_request_id: UUID


class ScoringPolicyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(min_length=1, max_length=100)


class PolicyRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    organization_id: str
    category: str
    version: int = Field(ge=1)
    effective_from: date
    effective_to: date | None = None
    currency: str
    officer_limit: Decimal
    manager_limit: Decimal
    director_threshold: Decimal
    mandatory_rules: tuple[str, ...]
    scoring_weights: dict[str, Decimal]

    @model_validator(mode="after")
    def dates_and_weights_are_valid(self) -> PolicyRecord:
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to cannot precede effective_from")
        if sum(self.scoring_weights.values(), Decimal(0)) != Decimal("1.00"):
            raise ValueError("scoring weights must total 1.00")
        return self


class PolicyStore:
    def __init__(self) -> None:
        self.policies: tuple[PolicyRecord, ...] = (
            PolicyRecord(
                id=DEMO_POLICY_ID,
                organization_id="org-demo",
                category="office-equipment",
                version=1,
                effective_from=date(2025, 1, 1),
                currency="INR",
                officer_limit=Decimal("200000.00"),
                manager_limit=Decimal("1000000.00"),
                director_threshold=Decimal("1000000.01"),
                mandatory_rules=(
                    "At least two comparable quotations are required",
                    "The selected vendor must be active and eligible",
                    "Budget must be confirmed before approval",
                ),
                scoring_weights={
                    "price": Decimal("0.40"),
                    "delivery": Decimal("0.20"),
                    "warranty": Decimal("0.15"),
                    "vendor_history": Decimal("0.15"),
                    "risk": Decimal("0.10"),
                },
            ),
        )
        self.request_context: dict[UUID, tuple[str, str, int, bool]] = {
            UUID("20000000-0000-4000-8000-000000000001"): (
                "org-demo",
                "office-equipment",
                2,
                True,
            )
        }
        self.available = True

    def effective_policy(
        self, organization_id: str, category: str, as_of: date
    ) -> PolicyRecord:
        matches = [
            policy
            for policy in self.policies
            if policy.organization_id == organization_id
            and policy.category.casefold() == category.casefold()
            and policy.effective_from <= as_of
            and (policy.effective_to is None or as_of <= policy.effective_to)
        ]
        if not matches:
            raise DomainFailure(
                ErrorCode.RESOURCE_NOT_FOUND, "No effective policy was found"
            )
        newest_version = max(policy.version for policy in matches)
        newest = [policy for policy in matches if policy.version == newest_version]
        if len(newest) > 1:
            raise DomainFailure(
                ErrorCode.CONFLICT,
                "Multiple policies are effective at the same version",
                details={"policy_ids": [str(policy.id) for policy in newest]},
            )
        return newest[0]


class PolicyService:
    def __init__(
        self, *, runtime: ToolRuntime | None = None, store: PolicyStore | None = None
    ) -> None:
        self.runtime = runtime or ToolRuntime("policy-mcp")
        self.store = store or PolicyStore()

    def _assert_store(self) -> None:
        if not self.store.available:
            from .runtime import DependencyUnavailable

            raise DependencyUnavailable("policy_store")

    async def get_procurement_policy(
        self,
        payload: CategoryPolicyInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: CategoryPolicyInput, identity: Any
        ) -> dict[str, Any]:
            self._assert_store()
            if request.organization_id != identity.organization_id:
                raise DomainFailure(
                    ErrorCode.FORBIDDEN,
                    "Policies from another organization cannot be accessed",
                )
            policy = self.store.effective_policy(
                request.organization_id, request.category, request.as_of
            )
            return policy.model_dump(mode="json")

        return await self.runtime.invoke(
            "get_procurement_policy",
            CategoryPolicyInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def check_budget_authority(
        self,
        payload: BudgetAuthorityInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: BudgetAuthorityInput, identity: Any
        ) -> dict[str, Any]:
            self._assert_store()
            if (
                request.user_id != identity.user_id
                and identity.role not in APPROVER_ROLES
            ):
                raise DomainFailure(
                    ErrorCode.FORBIDDEN,
                    "Only approvers may inspect another user's authority",
                )
            policy = self.store.effective_policy(
                identity.organization_id, "office-equipment", date.today()
            )
            if request.currency != policy.currency:
                raise DomainFailure(
                    ErrorCode.INVALID_ARGUMENT,
                    "Currency does not match the effective policy",
                    details={"expected_currency": policy.currency},
                )
            limits = {
                Role.PROCUREMENT_OFFICER: policy.officer_limit,
                Role.PROCUREMENT_MANAGER: policy.manager_limit,
                Role.FINANCE_APPROVER: policy.manager_limit,
                Role.DIRECTOR: Decimal("999999999999.00"),
                Role.ADMIN: Decimal("999999999999.00"),
                Role.REQUESTER: Decimal(0),
            }
            limit = limits[identity.role]
            return {
                "user_id": request.user_id,
                "authorized": request.amount <= limit,
                "authority_limit": str(limit),
                "amount": str(request.amount),
                "currency": request.currency,
                "policy_version": policy.version,
            }

        return await self.runtime.invoke(
            "check_budget_authority",
            BudgetAuthorityInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def get_required_approvers(
        self,
        payload: RequiredApproversInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: RequiredApproversInput, identity: Any
        ) -> dict[str, Any]:
            self._assert_store()
            policy = self.store.effective_policy(
                identity.organization_id, request.category, date.today()
            )
            if request.currency != policy.currency:
                raise DomainFailure(
                    ErrorCode.INVALID_ARGUMENT,
                    "Currency does not match the effective policy",
                    details={"expected_currency": policy.currency},
                )
            approvers = [Role.PROCUREMENT_MANAGER.value]
            if request.amount > policy.manager_limit:
                approvers.extend([Role.FINANCE_APPROVER.value, Role.DIRECTOR.value])
            return {
                "required_roles": approvers,
                "policy_id": str(policy.id),
                "policy_version": policy.version,
            }

        return await self.runtime.invoke(
            "get_required_approvers",
            RequiredApproversInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def check_mandatory_policy_rules(
        self,
        payload: ProcurementPolicyCheckInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(
            request: ProcurementPolicyCheckInput, identity: Any
        ) -> dict[str, Any]:
            self._assert_store()
            context = self.store.request_context.get(request.procurement_request_id)
            if context is None or context[0] != identity.organization_id:
                raise DomainFailure(
                    ErrorCode.RESOURCE_NOT_FOUND, "Procurement request not found"
                )
            policy = self.store.effective_policy(
                identity.organization_id, context[1], date.today()
            )
            failures = []
            if context[2] < 2:
                failures.append("At least two comparable quotations are required")
            if not context[3]:
                failures.append("Budget must be confirmed before approval")
            return {
                "compliant": not failures,
                "violations": failures,
                "evaluated_rules": list(policy.mandatory_rules),
                "policy_version": policy.version,
            }

        return await self.runtime.invoke(
            "check_mandatory_policy_rules",
            ProcurementPolicyCheckInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )

    async def get_scoring_policy(
        self,
        payload: ScoringPolicyInput | dict[str, Any],
        credential: Credential | dict[str, Any],
    ) -> ToolResponse:
        async def handler(request: ScoringPolicyInput, identity: Any) -> dict[str, Any]:
            self._assert_store()
            policy = self.store.effective_policy(
                identity.organization_id, request.category, date.today()
            )
            return {
                "policy_id": str(policy.id),
                "version": policy.version,
                "effective_from": policy.effective_from.isoformat(),
                "weights": {
                    key: str(value) for key, value in policy.scoring_weights.items()
                },
            }

        return await self.runtime.invoke(
            "get_scoring_policy",
            ScoringPolicyInput,
            payload,
            credential,
            READ_ROLES,
            handler,
        )


def build_server(service: PolicyService | None = None) -> FastMCP:
    implementation = service or PolicyService()
    server = FastMCP("ProcureFlow Policy MCP", json_response=True, stateless_http=True)

    @server.tool()
    async def health(request: HealthInput) -> dict[str, Any]:
        """Report policy-store availability."""
        dependencies = (
            {"policy_store": implementation.store.available}
            if request.include_dependencies
            else {}
        )
        return response_dict(implementation.runtime.health(dependencies=dependencies))

    @server.tool()
    async def get_procurement_policy(
        request: CategoryPolicyInput, credential: Credential
    ) -> dict[str, Any]:
        """Get the single effective version of a category policy."""
        return response_dict(
            await implementation.get_procurement_policy(request, credential)
        )

    @server.tool()
    async def check_budget_authority(
        request: BudgetAuthorityInput, credential: Credential
    ) -> dict[str, Any]:
        """Check a user's authority against the effective policy."""
        return response_dict(
            await implementation.check_budget_authority(request, credential)
        )

    @server.tool()
    async def get_required_approvers(
        request: RequiredApproversInput, credential: Credential
    ) -> dict[str, Any]:
        """Resolve required approval roles for amount and category."""
        return response_dict(
            await implementation.get_required_approvers(request, credential)
        )

    @server.tool()
    async def check_mandatory_policy_rules(
        request: ProcurementPolicyCheckInput, credential: Credential
    ) -> dict[str, Any]:
        """Evaluate mandatory policy rules for a procurement request."""
        return response_dict(
            await implementation.check_mandatory_policy_rules(request, credential)
        )

    @server.tool()
    async def get_scoring_policy(
        request: ScoringPolicyInput, credential: Credential
    ) -> dict[str, Any]:
        """Get immutable versioned scoring weights for a category."""
        return response_dict(
            await implementation.get_scoring_policy(request, credential)
        )

    return server


policy_service = PolicyService()
mcp = build_server(policy_service)


if __name__ == "__main__":
    mcp.run(transport="stdio")
