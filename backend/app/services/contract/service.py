"""Loan contract validation service (Phase 1 implementation)."""

from collections.abc import Iterable

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ContractValidationError, UnsupportedConventionError
from app.services.contract.domain import (
    ContractFee,
    FeeType,
    LoanContract,
    PaymentFrequency,
    RoundingPolicy,
)


class ContractValidationService:
    """Validates explicit loan contract parameters and calculation-policy bindings.

    Supported initial loan product: fixed-rate amortising loan.
    Contractual values are never silently defaulted when missing.
    """

    def validate_contract(self, contract: LoanContract) -> LoanContract:
        """Validate an instantiated LoanContract domain object and return it."""
        if not isinstance(contract, LoanContract):
            raise ContractValidationError(
                "Expected a LoanContract domain instance.",
                details={"received_type": type(contract).__name__},
            )
        return contract

    def build_validated_contract(
        self,
        *,
        contract_id: str,
        principal_amount: object,
        annual_interest_rate: object,
        tenure_months: int,
        disbursement_date: object,
        first_payment_date: object,
        payment_frequency: PaymentFrequency | str,
        currency: str,
        day_count_convention: DayCountConvention | str,
        rounding_mode: RoundingMode | str,
        monetary_precision: int,
        payment_allocation_order: PaymentAllocationOrder | str,
        applicable_fees: Iterable[ContractFee] = (),
    ) -> LoanContract:
        """Construct and strictly validate a LoanContract without silent defaults."""
        freq = self._parse_payment_frequency(payment_frequency)
        day_count = self._parse_enum(
            day_count_convention, DayCountConvention, "day_count_convention"
        )
        r_mode = self._parse_enum(rounding_mode, RoundingMode, "rounding_mode")
        alloc_order = self._parse_enum(
            payment_allocation_order, PaymentAllocationOrder, "payment_allocation_order"
        )

        rounding_policy = RoundingPolicy(
            rounding_mode=r_mode,
            monetary_precision=monetary_precision,
        )
        return LoanContract(
            contract_id=contract_id,
            principal_amount=principal_amount,  # type: ignore[arg-type]
            annual_interest_rate=annual_interest_rate,  # type: ignore[arg-type]
            tenure_months=tenure_months,
            disbursement_date=disbursement_date,  # type: ignore[arg-type]
            first_payment_date=first_payment_date,  # type: ignore[arg-type]
            payment_frequency=freq,
            currency=currency,
            day_count_convention=day_count,
            rounding_policy=rounding_policy,
            payment_allocation_order=alloc_order,
            applicable_fees=tuple(applicable_fees),
        )

    @staticmethod
    def build_fee(
        *,
        fee_code: str,
        fee_type: FeeType | str,
        amount: object,
        currency: str,
        description: str | None = None,
    ) -> ContractFee:
        """Construct and validate a ContractFee domain object."""
        parsed_type = ContractValidationService._parse_enum(
            fee_type, FeeType, "fee_type"
        )
        return ContractFee(
            fee_code=fee_code,
            fee_type=parsed_type,
            amount=amount,  # type: ignore[arg-type]
            currency=currency,
            description=description,
        )

    @staticmethod
    def _parse_payment_frequency(value: PaymentFrequency | str) -> PaymentFrequency:
        if isinstance(value, PaymentFrequency):
            return value
        try:
            return PaymentFrequency(str(value).strip().upper())
        except ValueError as exc:
            raise UnsupportedConventionError(
                f"Unsupported payment_frequency '{value}'. "
                "Phase 1 supports MONTHLY only.",
                details={"payment_frequency": value},
            ) from exc

    @staticmethod
    def _parse_enum(value: object, enum_cls: type, field_name: str):
        if isinstance(value, enum_cls):
            return value
        try:
            return enum_cls(str(value).strip().upper())
        except ValueError as exc:
            allowed = [member.value for member in enum_cls]
            raise ContractValidationError(
                f"Invalid {field_name} '{value}'. Allowed values: {allowed}.",
                details={"field": field_name, "value": value, "allowed": allowed},
            ) from exc
