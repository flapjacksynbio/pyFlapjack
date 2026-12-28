import numpy as np
import flapjack
from flapjack import Flapjack
from flapjack._simulation import new_assay
import sys

def step(p, signal1, signal2, growth_rate, dt):
    '''
    Update protein levels p according to signal
    '''
    phi1 = growth_rate * signal1**2 / (1 + signal1**2)
    phi2 = growth_rate * signal2**2 / (1 + signal2**2)
    dpdt = phi1 + phi2 - growth_rate * p
    return p + dpdt*dt

def main(argv):
    if len(argv)<3:
        print('''
        Usage:
            python simulate_heatmap.py "<Assay name>" "<Description>"
        ''')
        return
    assay_name = argv[1]
    assay_description = argv[2]

    fj = Flapjack.from_env()

    assay_id = new_assay(fj, 'Inducible promoter simulation',
                         'Simulation of inducible gene expression',
                         assay_name, assay_description)
    if assay_id is None:
        return

    # Reuse matching metadata without asking to modify existing records.
    media = fj.create('media', confirm=False, name='Simulated media',
                      description='Gompertz growth model')
    strain = fj.create('strain', confirm=False, name='Simulated strain',
                       description='Gompertz growth model')

    # Get or create the DNA and vector
    dna = fj.create('dna', confirm=False, name='pSIM1')
    vector = fj.create('vector', confirm=False, name='pSIM1', dnas=[dna.id[0]])

    # Get or create the chemicals
    chemical1 = fj.create('chemical', confirm=False, name='A', description='Simulated inducer')
    chemical2 = fj.create('chemical', confirm=False, name='B', description='Simulated inducer')

    # Get or create the signals
    signal = fj.create('signal', confirm=False, name='SFP', color='green',
                       description='Simulated fluorescent protein')
    od = fj.create('signal', confirm=False, name='SOD', color='black', description='Simulated OD')

    # Create the samples
    # Loop over inducer 1
    for i in range(12):
        # Inducer A concentration
        conc1 = 10**(i/2-3)
        # Create supplement for inducer A
        supp_name = chemical1.name[0] + f' {conc1}'
        supplement1 = fj.create('supplement', confirm=False, name=supp_name,
                                chemical=chemical1.id[0], concentration=conc1)
        # Loop over inducer 2
        for j in range(12):
            # Inducer B concentration
            conc2 = 10**(j/2-3)
            # See if a supplement already exists
            supp_name = chemical2.name[0] + f' {conc2}'
            supplement2 = fj.create('supplement', confirm=False, name=supp_name,
                                    chemical=chemical2.id[0], concentration=conc2)
            # Create a new sample
            supplements = [supplement1.id[0], supplement2.id[0]]
            sample = fj.insert('sample',
                               row=i, col=j,
                               media=media.id[0],
                               strain=[strain.id[0]],
                               vector=vector.id[0],
                               assay=assay_id,
                               supplements=supplements)
            # Create the measurements for this sample
            dt = 24/100
            p = 0
            series = [[] for _ in range(2)]
            for t in range(100):
                growth_rate = flapjack.gompertz_growth_rate(t*dt, 0.01, 1, 1, 4)
                odval = flapjack.gompertz(t*dt, 0.01, 1, 1, 4)
                series[0].append(p * odval)
                series[1].append(odval)
                p = step(p, conc1, conc2, growth_rate, dt)
            for channel, values in zip([signal, od], series):
                fj.upload_measurements({"Time": np.arange(100) * dt, "Measurement": values},
                                       sample=sample['id'], signal=channel.id[0])

if __name__=='__main__':
    main(sys.argv)
