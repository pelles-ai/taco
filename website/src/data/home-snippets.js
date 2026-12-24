// The code on the homepage. Each one is a whole file that runs as it is.
// scripts/check-snippets.py runs them against real agents in CI, so change
// the script when a new one needs different agents.

export const SERVE = `import uvicorn
from taco import ConstructionAgentCard, ConstructionSkill, TacoAgent
from taco import make_artifact, make_data_part

card = ConstructionAgentCard(
    name="My Mechanical Agent",
    url="http://localhost:8080",      # where others can reach it
    trade="mechanical",
    csi_divisions=["22", "23"],
    skills=[ConstructionSkill(
        id="price-change",
        task_type="change-order-analysis",
        output_schema="change-order-v1",
    )],
)
agent = TacoAgent(card)

async def price_change(task, data):
    # Your own code goes here. A real answer follows change-order-v1.
    return make_artifact(parts=[make_data_part({"totalCostImpact": 118900})])

agent.register_handler("change-order-analysis", price_change)

if __name__ == "__main__":
    uvicorn.run(agent.app, host="127.0.0.1", port=8080)`;

export const ASK = `import asyncio
from taco import Ask, ConstructionAgentCard, TacoAgent

card = ConstructionAgentCard(
    name="My Contractor", trade="general", csi_divisions=["01"], skills=[])
agent = TacoAgent(card, peers=["https://mech.example/", "https://elec.example/"])

async def main():
    await agent.discover_peers()
    trades = agent.find_peers("change-order-analysis")
    result = await agent.fan_out(
        [Ask(peer, "change-order-analysis", {"drawing": "M-201"}) for peer in trades],
        deadline=60,             # seconds; late agents are canceled
        basis={"M-201": "4"},    # the drawing revision to work from
        hop="subcontracted",     # they are other companies
    )
    for reply in result.answers:
        print(reply.peer.name, reply.data["totalCostImpact"])
    for reply in result.not_usable:       # asked, but no usable answer
        print(reply.peer.name, reply.state, reply.reason)
    for url in result.missing_peers:      # never reached, so never asked
        print(url, "could not be reached")
    await agent.close()

asyncio.run(main())`;

export const ROUNDS = `import asyncio
from taco import Ask, ConstructionAgentCard, TacoAgent

card = ConstructionAgentCard(
    name="My Contractor", trade="general", csi_divisions=["01"], skills=[])
agent = TacoAgent(card, peers=["https://mech.example/", "https://elec.example/"])

def questions(answers):
    # One answer often changes the next question. Given the answers so far,
    # return everything that should be asked. TACO sends what changed.
    needs = {}
    for reply in answers:
        for need in reply.data.get("needs", []):
            needs.setdefault(need["trade"], []).append(need["kind"])
    return [
        Ask(peer, "change-order-analysis", {"needs": needs.get(peer.trade, [])})
        for peer in agent.find_peers("change-order-analysis")
        if peer.trade == "mechanical" or peer.trade in needs
    ]

async def main():
    await agent.discover_peers()
    result = await agent.coordinate(questions, deadline=600, hop="subcontracted")
    if result.complete and not result.missing_peers:
        print("Total", sum(r.data["totalCostImpact"] for r in result.answers))
    else:
        print("No total yet:", result.stopped, result.not_usable, result.missing_peers)
    await agent.close()

asyncio.run(main())`;

export const APPROVE = `import uvicorn
from taco import ConstructionAgentCard, ConstructionSkill, TacoAgent
from taco import make_artifact, make_data_part, request_approval

card = ConstructionAgentCard(
    name="My Electrical Agent", url="http://localhost:8080",
    trade="electrical", csi_divisions=["26"],
    skills=[ConstructionSkill(
        id="price-change", task_type="change-order-analysis",
        output_schema="change-order-v1")],
)
agent = TacoAgent(card)

async def firm_price(task, data):
    price = make_artifact(parts=[make_data_part({"totalCostImpact": 41000})])
    # Waits here. No message from another agent can approve it.
    return await request_approval(price, commitment="firm-offer")

agent.register_handler("change-order-analysis", firm_price)

# Your own screen lists agent.pending_approvals() and, behind
# your own login, calls this for the one a person approves.
def approve(approval_id, person):
    agent.approve(approval_id, person=person)

if __name__ == "__main__":
    uvicorn.run(agent.app, host="127.0.0.1", port=8080)`;
